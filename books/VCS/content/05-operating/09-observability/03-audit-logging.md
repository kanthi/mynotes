---
title: Audit Logging
---

# Audit Logging

Operational logs exist to debug availability; audit logs exist to establish accountability. An audit log answers **who** performed **what** action on **which resource**, **when**, from **where**, and with **what outcome**—and it must remain trustworthy even if an administrator or attacker later gains shell access to the VCS application node.

## Mandatory VCS Audit Event Taxonomy

A production audit stream captures both control-plane governance changes and data-plane ref mutations:

| Category | Events to Capture | Critical Metadata |
| :--- | :--- | :--- |
| **Authentication & Identity** | Login, MFA enrollment/disable, SSO assertion, PAT/SSH key add/revoke | `actor_id`, `source_ip`, `auth_method`, `key_fingerprint`, `token_scopes` |
| **Authorization & RBAC** | Org/repo role grant or escalation, team membership change, deploy key write-access | `actor_id`, `target_user`, `repo`, `old_role`, `new_role` |
| **Repository Governance** | Branch protection edit/bypass, visibility change (`private` -> `public`), repo transfer/delete | `actor_id`, `repo`, `rule_diff`, `bypass_reason` |
| **Ref & Content Mutations** | Branch create/delete, force-push (`non-fast-forward`), tag overwrite/delete, git-lfs delete | `actor_id`, `repo`, `refname`, `old_oid`, `new_oid`, `transport` |
| **Administrative / Break-Glass** | Impersonation start/stop, site-admin CLI tasks, runner registration token creation | `admin_id`, `impersonated_user`, `ticket_id` |

## Tamper-Evident Audit Sinks

Storing audit events solely in a local PostgreSQL table (`audit_events`) inside the same database cluster that the VCS application uses violates separation of duties: anyone with superuser or compromised migration credentials can `DELETE` or `UPDATE` rows.

In 2025–2026 production architectures, stream audit events out-of-band to an immutable sink:

1. **WORM Object Storage**: Ship batched, signed JSONL audit files every 60 seconds to an S3 bucket configured with **S3 Object Lock in Compliance mode** (cannot be deleted or overwritten even by the cloud root account until the retention period expires).
2. **Cryptographic Hash Chaining**: Link each audit record to the previous record's SHA-256 digest (or HMAC-SHA256 with an offline/KMS-held key) so any deleted or modified line breaks verification.

The following Python module implements an append-only, HMAC-chained audit writer and verifier suitable for wrapping server-side Git hooks or platform webhook sinks:

```python
#!/usr/bin/env python3
"""Append-only HMAC-chained audit logger and verifier."""

import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

GENESIS_HASH = "0" * 64


def compute_hmac(key: bytes, prev_hash: str, payload_json: str) -> str:
    mac = hmac.new(key, f"{prev_hash}:{payload_json}".encode("utf-8"), hashlib.sha256)
    return mac.hexdigest()


def append_event(log_path: Path, key: bytes, event: dict) -> str:
    prev_hash = GENESIS_HASH
    if log_path.exists() and log_path.stat().st_size > 0:
        last_line = log_path.read_text().splitlines()[-1]
        prev_hash = json.loads(last_line)["hmac"]

    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "event": event,
        "prev_hash": prev_hash,
    }
    canonical = json.dumps(record["event"], sort_keys=True, separators=(",", ":"))
    record["hmac"] = compute_hmac(key, prev_hash, f"{record['ts']}|{canonical}")

    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, separators=(",", ":")) + "\n")
    return record["hmac"]


def verify_chain(log_path: Path, key: bytes) -> tuple[bool, int]:
    expected_prev = GENESIS_HASH
    count = 0
    for lineno, raw in enumerate(log_path.read_text().splitlines(), start=1):
        rec = json.loads(raw)
        if rec["prev_hash"] != expected_prev:
            print(f"Chain break at line {lineno}: prev_hash mismatch", file=sys.stderr)
            return False, count
        canonical = json.dumps(rec["event"], sort_keys=True, separators=(",", ":"))
        expected_hmac = compute_hmac(key, expected_prev, f"{rec['ts']}|{canonical}")
        if not hmac.compare_digest(rec["hmac"], expected_hmac):
            print(f"Tamper detected at line {lineno}: invalid HMAC", file=sys.stderr)
            return False, count
        expected_prev = rec["hmac"]
        count += 1
    return True, count


if __name__ == "__main__":
    secret = b"replace-with-kms-derived-key"
    audit_file = Path("/tmp/vcs-audit-chain.jsonl")
    append_event(
        audit_file,
        secret,
        {
            "actor": "alice",
            "action": "ref.force_push",
            "repo": "org/payments",
            "ref": "refs/heads/release-2026.1",
            "old_oid": "1111111111111111111111111111111111111111",
            "new_oid": "2222222222222222222222222222222222222222",
        },
    )
    ok, total = verify_chain(audit_file, secret)
    print(f"Verified={ok}, records={total}")
    sys.exit(0 if ok else 1)
```

> [!IMPORTANT]
> For production use, rotate the HMAC key periodically with an explicit key-ID (`kid`) field and ship finalized segments to write-once external storage. Local hash chaining detects tampering after the fact, whereas off-host WORM storage prevents an attacker from deleting the entire file.

## Capturing Authenticated Identity in Server Hooks

Git's `post-receive` hook receives `(old_oid, new_oid, refname)` on stdin, but Git itself does not know the platform user. Always bind the hook's audit record to environment variables injected by the hosting platform's SSH/HTTP gateway:

- **GitLab**: `GL_ID` (`user-42` or `key-108`), `GL_USERNAME`, `GL_PROTOCOL` (`ssh` or `web`/`http`).
- **Gitea / Forgejo**: `GITEA_PUSHER_ID`, `GITEA_PUSHER_NAME`, `GITEA_PUSHER_EMAIL`.
- **Custom Gitolite / SSH**: `SSH_CONNECTION` + `GL_USER` / forced-command key ID.

## Failure Modes in Audit Logging

- **Silent audit drop on disk full or network partition**: If the audit shipper drops events silently when S3 or SIEM endpoints are unreachable, compliance gaps go unnoticed for months. Buffer to a dedicated local spool partition with monitoring on spool age, and configure fail-closed policy (`exit 1` in `pre-receive`) for high-assurance repositories.
- **Unlogged break-glass console sessions**: Running `rails console`, `gitea admin`, or direct `psql` updates during incident response often bypasses HTTP audit middleware. Require all break-glass sessions to run inside audited bastion hosts with session recording and mandatory ticket references.
- **Missing read-access audit for sensitive IP**: Standard Git hosting platforms log writes (`push`) by default, while `git clone` and `git fetch` events are treated as ephemeral access logs. For regulated repositories, retain `upload-pack` access logs with `actor_id` and `repo` in the audit tier.
