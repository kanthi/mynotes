---
title: Security Monitoring
---

# Security Monitoring

A Git hosting platform concentrates source code, infrastructure-as-code definitions, CI/CD secrets, and deployment pipelines behind a single authentication boundary. Unlike stateless web applications, a compromised credential on a VCS forge does not merely expose a database row—it grants direct read access to intellectual property and write access to the software supply chain. Security monitoring turns raw protocol, authentication, and API telemetry into actionable detections and rapid containment.

## Threat Surface of a Modern VCS Platform

Security telemetry must cover four distinct planes because attackers pivot across them:

| Plane | Primary Signals | High-Risk Threat Vectors |
| --- | --- | --- |
| Identity and Access | OIDC/SAML assertions, SSH key fingerprints, PAT creation/use | Credential stuffing, stolen PATs, rogue SSH key registration |
| Git Wire Protocol | `git-upload-pack`, `git-receive-pack`, ref updates, pack sizes | Bulk repository exfiltration, force-push tampering, hook bypass |
| Forge Control Plane | API calls, webhook edits, branch-protection changes, org invites | Privilege escalation, webhook secret exfiltration, rule relaxation |
| Compute and Runners | Ephemeral runner registrations, job token scopes, egress logs | Runner hijacking, CI secret dumping, malicious artifact injection |

> [!IMPORTANT]
> Monitoring only the web UI and REST/GraphQL API leaves a blind spot: most source-code exfiltration and history tampering occurs over SSH (`git-upload-pack` and `git-receive-pack`), which bypasses HTTP reverse proxies entirely.

## Signal Collection and Normalization

Every security event needs a normalized tuple—`(timestamp_utc, actor_id, auth_method, source_ip, repo_id, action, outcome)`—shipped from the forge into your SIEM or log lake via [log aggregation](02-log-aggregation.md) and [audit logging](03-audit-logging.md).

### SSH and Git Wire Telemetry

Configure your SSH bastion or forge SSH daemon (such as OpenSSH or Gitea/GitLab built-in SSH) to log the exact public key SHA-256 fingerprint alongside the `SSH_ORIGINAL_COMMAND` and the repository path. On the Git server side, enable `GIT_TRACE2_EVENT` (JSON-structured telemetry introduced in Git 2.22+) for server-side `upload-pack` and `receive-pack` invocations so you capture negotiated capabilities, shallow/filter flags, and bytes transferred.

```bash
# Enable structured Trace2 JSON logging on a self-hosted Git server
git config --system trace2.eventTarget /var/log/git/trace2.jsonl
git config --system trace2.eventBrief true
git config --system trace2.eventNesting 3
```

With `trace2.eventTarget` active, every clone or push emits structured JSON lines containing `cmd_name`, `data` payloads (`transfer` byte counts, `pack-objects` object counts), and exit codes. Pair this with SSH key fingerprints from `sshd` to attribute every byte transferred to a specific key.

### Forge Audit Streams

Stream structured audit events (via webhook, OpenTelemetry, or S3/Kafka sinks) for control-plane mutations:
- Personal Access Token (PAT) and deploy-key creation, scope changes, and expiration overrides.
- Branch-protection or ruleset modifications, especially disabling required reviews or signed-commit checks.
- Addition of external collaborators, service accounts, or OAuth/GitHub App installations.
- Self-hosted runner registration tokens issued or redeemed from unexpected ASN/IP ranges.

## Detection Engineering

Static threshold alerts drown responders in false positives from CI bots. Effective detections separate human identities from machine identities, baseline normal clone behavior per user, and correlate control-plane mutations with data-plane activity.

### PromQL Rules for Protocol Anomalies

If your forge exports Prometheus metrics (such as Gitaly/Workhorse, Gitea, or custom Trace2 exporters), alert on sudden spikes in `git-upload-pack` volume by a non-CI actor:

```yaml
groups:
  - name: vcs-security-detections
    rules:
      - alert: AnomalousRepoExfiltration
        expr: |
          sum by (actor_id, auth_type) (
            increase(vcs_git_upload_pack_repos_total{actor_type="human"}[15m])
          ) > 25
        for: 2m
        labels:
          severity: high
        annotations:
          summary: "Human identity cloned/fetched >25 distinct repos in 15m"
          description: "Actor {{ $labels.actor_id }} via {{ $labels.auth_type }} exceeded exfiltration threshold."

      - alert: ProtectedBranchProtectionDisabled
        expr: |
          increase(vcs_audit_branch_protection_disabled_total[5m]) > 0
        for: 0m
        labels:
          severity: critical
        annotations:
          summary: "Branch protection rule weakened or removed"
```

### Python Correlation for Impossible Travel and Token Abuse

The following script processes normalized JSONL audit logs to detect two high-signal compromises: a single PAT used from two distinct Autonomous System Numbers (ASNs) within 10 minutes, and a PAT created shortly before an immediate bulk clone.

```python
#!/usr/bin/env python3
"""Correlate VCS audit JSONL logs for PAT ASN hopping and rapid exfiltration."""

import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta


def parse_ts(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def analyze_events(lines):
    token_asns = defaultdict(list)       # token_id -> [(ts, asn, ip)]
    token_created = {}                   # token_id -> ts
    token_clones = defaultdict(set)      # token_id -> {repo_id}

    for line in lines:
        ev = json.loads(line)
        ts = parse_ts(ev["timestamp_utc"])
        action = ev["action"]
        token_id = ev.get("token_id")

        if action == "pat.create" and token_id:
            token_created[token_id] = ts

        elif token_id and action in ("git.upload_pack", "api.read"):
            asn = ev.get("source_asn", "unknown")
            ip = ev.get("source_ip", "unknown")
            for prev_ts, prev_asn, prev_ip in token_asns[token_id]:
                if prev_asn != asn and abs(ts - prev_ts) <= timedelta(minutes=10):
                    print(
                        f"[HIGH] Token ASN hop: token={token_id} "
                        f"{prev_asn}({prev_ip}) -> {asn}({ip}) within 10m"
                    )
            token_asns[token_id].append((ts, asn, ip))

            if action == "git.upload_pack":
                token_clones[token_id].add(ev["repo_id"])
                created_at = token_created.get(token_id)
                if created_at and (ts - created_at) <= timedelta(minutes=15):
                    if len(token_clones[token_id]) >= 10:
                        print(
                            f"[CRITICAL] Rapid post-creation exfiltration: "
                            f"token={token_id} cloned {len(token_clones[token_id])} repos"
                        )


if __name__ == "__main__":
    analyze_events(sys.stdin)
```

> [!TIP]
> Require short-lived, fine-grained tokens scoped to specific repositories rather than classic wildcard PATs. When a scoped token is compromised, its blast radius is bounded by design and its anomalous cross-repo attempts generate immediate `403 Forbidden` signals.

## Automated Containment and Forensics

When a high-confidence alert fires, manual ticket queues are too slow. Automated playbooks should execute reversible containment while preserving forensic evidence:

1. **Revoke active credentials**: Immediately revoke the suspect PAT, disable the SSH key fingerprint, and terminate active OIDC/web sessions for the actor.
2. **Quarantine runners**: If a CI runner token is implicated, drain and cordon the runner host and snapshot its volatile memory/filesystem before termination.
3. **Freeze garbage collection**: Temporarily disable `git gc` and `git maintenance` on affected repositories so dangling commits, force-pushed refs, and reflog entries remain intact for investigation.
4. **Verify ref integrity**: Compare current `refs/heads/*` and `refs/tags/*` against the last known-good audit snapshot and inspect [signed commits](../05-security/01-signed-commits-on-server.md) for signature mismatches.

```bash
# Forensic snapshot of refs and reflogs before any cleanup runs
git for-each-ref --format='%(objectname) %(refname) %(creatordate:iso8601)' > /forensics/refs.txt
git log --all --walk-reflogs --format='%H %gd %gs %an <%ae> %cI' > /forensics/reflogs.txt
git fsck --full --no-dangling > /forensics/fsck.txt
```

## Failure Modes in Security Monitoring

- **Audit pipeline backpressure**: If your SIEM sink blocks or drops events during a clone storm, attackers can mask exfiltration behind noisy traffic. Use a local disk-backed buffer (such as Vector or Fluent Bit with file-backed queues) and alert on dropped-event counters.
- **Unattributed shared accounts**: Service accounts or shared deploy keys used by multiple teams make [tracing user actions](04-tracing-user-actions.md) impossible. Enforce one-key-per-workload and short-lived OIDC workload identities.
- **Clock skew across components**: If SSH bastions, Git storage nodes, and IdPs drift by even a few seconds, correlation rules like ASN-hop or post-creation exfiltration misfire. Run `chrony` across all nodes and normalize all logs to UTC ISO-8601.
- **Alert fatigue from CI automation**: Without an explicit `actor_type` tag separating ephemeral CI tokens from human users, legitimate parallel builds trigger exfiltration alerts and condition responders to ignore them. Always pair security detections with [platform hardening](../05-security/06-platform-hardening.md) controls so prevention and detection reinforce each other.
