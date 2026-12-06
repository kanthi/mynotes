---
title: Theory
---
# Theory: Authn is Who; Authz is What a Ref May Do

Git itself has no concept of users, roles, or permissions. A commit object stores arbitrary `author` and `committer` strings copied from `user.name` and `user.email`, and the core wire protocols (`git-upload-pack` for reads, `git-receive-pack` for writes) operate purely on object graphs and reference updates. Every security boundary in a version control system lives in the **outer platform layer** that terminates transport, authenticates the caller, and gates access to repositories and refs.

## Authentication vs. Authorization

- **Authentication (Authn)** binds a transport credential—an SSH public key, a fine-grained Personal Access Token, an OAuth/OIDC bearer token, or an mTLS certificate—to a canonical **principal** (a human user, bot account, or CI workload).
- **Authorization (Authz)** evaluates a policy function `allow(principal, action, resource, context)` to decide whether that principal may perform the requested operation on a specific repository, branch, or tag.

```text
Client (git push)
  │
  ▼
[1. Transport Termination]  SSH (port 22) or HTTPS (port 443)
  │
  ▼
[2. Authentication (Authn)] Map key/token -> canonical principal (e.g. alice, ci-bot)
  │
  ▼
[3. Coarse Authz]           Can principal execute git-upload-pack or git-receive-pack on repo?
  │
  ▼
[4. Ref-Level Authz]        pre-receive / update hook evaluates (old_oid, new_oid, refname)
```

> [!IMPORTANT]
> Never confuse Git commit metadata (`Author: alice@example.com`) with authenticated identity. Any developer can run `git commit --amend --author="CTO <cto@example.com>"` locally. Only transport authentication proves who pushed, and only cryptographic commit/tag signatures (`gpgsig`) prove who signed an object.

## Why Ref-Level Authorization Matters

Coarse repository permissions (`read`, `write`, `admin`) fail in real engineering workflows. A developer with `write` access needs to push freely to `refs/heads/feature/*` while being blocked from force-pushing or directly committing to `refs/heads/main` or `refs/tags/v*`.

Git enforces ref-level policy inside the server-side `pre-receive` hook. When `git-receive-pack` receives packfile objects, it writes them to a temporary quarantine directory and invokes `pre-receive`, passing one line per ref update on standard input:

```text
<old-oid> <new-oid> <refname>
```

- `old-oid` is `0000000000000000000000000000000000000000` (40 or 64 zeros for SHA-1/SHA-256) when creating a new ref.
- `new-oid` is all zeros when deleting a ref.
- If `pre-receive` exits non-zero, **all** ref updates in that push are rejected atomically, and quarantined objects are discarded.

### Runnable Ref-Policy Hook Example

The following `pre-receive` hook demonstrates how a Git server enforces ref-level authorization using the authenticated principal injected by the SSH/HTTP shim (`GIT_PRINCIPAL`):

```python
#!/usr/bin/env python3
"""Server-side pre-receive hook enforcing ref-level authorization."""

import os
import subprocess
import sys

ZERO_OID = "0" * 40
RELEASE_ADMINS = {"release-bot", "alice"}
PROTECTED_BRANCHES = {"refs/heads/main", "refs/heads/production"}


def is_fast_forward(old_oid: str, new_oid: str) -> bool:
    if old_oid.startswith(ZERO_OID) or new_oid.startswith(ZERO_OID):
        return True
    res = subprocess.run(
        ["git", "merge-base", "--is-ancestor", old_oid, new_oid],
        check=False,
    )
    return res.returncode == 0


def main() -> int:
    principal = os.environ.get("GIT_PRINCIPAL", "")
    if not principal:
        print("REJECT: missing authenticated principal", file=sys.stderr)
        return 1

    for raw_line in sys.stdin:
        old_oid, new_oid, refname = raw_line.strip().split(" ", 2)

        if refname in PROTECTED_BRANCHES:
            if principal not in RELEASE_ADMINS:
                print(f"REJECT: {principal} cannot push directly to {refname}", file=sys.stderr)
                return 1
            if not is_fast_forward(old_oid, new_oid):
                print(f"REJECT: non-fast-forward update denied on {refname}", file=sys.stderr)
                return 1

        if refname.startswith("refs/tags/v") and principal not in RELEASE_ADMINS:
            print(f"REJECT: only release admins may create/modify {refname}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

## Transport Identity vs. Cryptographic Object Identity

In high-assurance environments, transport Authn/Authz is necessary but insufficient:

1. **Transport Authn** answers: *Who is connected to the server right now?* (verified by SSH key or OIDC/PAT).
2. **Object Signature** answers: *Did the claimed author's private key sign this exact commit tree and parent history?* (verified by `git verify-commit` / `git verify-tag` using GPG, SSH, or Sigstore `gitsign`).

If a build server or forge admin account is compromised, an attacker could inject an unsigned commit into `main` unless branch protection requires verified commit signatures from trusted keys.

## Common Identity Failure Modes

- **Shared Deploy Keys as Confused Deputies**: Granting write access to a shared SSH deploy key across multiple CI jobs eliminates per-actor attribution. When an unauthorized push occurs, audit logs show only the shared key fingerprint.
- **TOCTOU Between Web UI and Direct Push**: A branch protection rule that checks CI status only in the web UI merge button—while leaving `git-receive-pack` unrestricted—allows any user with write access to bypass checks via `git push`.
- **Stale Authorization Caches**: Caching LDAP/SAML group memberships for hours in a Git reverse proxy allows a recently offboarded engineer to continue pushing until the TTL expires.
