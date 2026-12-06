---
title: Support and SLAs
---

# Support and SLAs

A version control outage halts every engineer, CI pipeline, and production deployment simultaneously. Yet many teams measure VCS availability with a superficial HTTP `/healthz` check on the web UI while ignoring SSH deadlocks, slow `git-upload-pack` negotiations, or 20-minute CI runner queues. Production-grade support and Service Level Agreements (SLAs) tie user-facing Service Level Indicators (SLIs) to concrete error budgets, automated diagnostics, and disciplined escalation paths.

## Meaningful SLIs and SLOs for VCS Platforms

Split VCS reliability into three independent planes because each fails differently and impacts different workflows:

| Plane | Primary SLI | Typical 30-Day SLO | Why `/healthz` Misses It |
| --- | --- | --- | --- |
| Git Data Plane | `git-upload-pack` & `git-receive-pack` success rate + p99 TTFB | 99.95% success; p99 < 2s TTFB | Web app stays `200 OK` while `sshd` or Gitaly exhausts file descriptors |
| Forge Control Plane | API/UI `2xx`/`3xx` ratio (excluding `4xx` client errors) | 99.9% availability | DB lock contention on PR merges stalls writes while reads pass |
| CI/CD Dispatch | Time from webhook/push event to runner job start | p95 < 30s queue wait | Forge is up, but runner autoscaler or container registry is wedged |

### Error Budgets and Release Gating

A 30-day availability target translates directly into an allowable downtime budget:

- **99.9% ("three nines")**: 43.8 minutes/month.
- **99.95%**: 21.9 minutes/month.
- **99.99% ("four nines")**: 4.38 minutes/month.

When a platform burns more than 50% of its monthly error budget in a single week (for example, from a bad Git upgrade or NFS storage stall), freeze non-emergency schema migrations and feature rollouts until reliability work restores headroom.

## Multi-Window Burn-Rate Alerting

Alerting on raw error percentages pages engineers during brief CI blips. Instead, use multi-window, multi-burn-rate Prometheus rules on your [operational metrics](../09-observability/01-operational-metrics.md) so you page only when the error budget is genuinely threatened:

```yaml
groups:
  - name: vcs-slo-burn-rate
    rules:
      - record: vcs:git_upload_pack:error_ratio_5m
        expr: |
          sum(rate(vcs_git_upload_pack_requests_total{status="error"}[5m]))
          /
          sum(rate(vcs_git_upload_pack_requests_total[5m]))

      - record: vcs:git_upload_pack:error_ratio_1h
        expr: |
          sum(rate(vcs_git_upload_pack_requests_total{status="error"}[1h]))
          /
          sum(rate(vcs_git_upload_pack_requests_total[1h]))

      - alert: GitDataPlaneErrorBudgetBurnFast
        # 14.4x burn rate consumes 2% of a 30-day (99.95%) budget in 1 hour
        expr: |
          vcs:git_upload_pack:error_ratio_5m > (14.4 * 0.0005)
          and
          vcs:git_upload_pack:error_ratio_1h > (14.4 * 0.0005)
        for: 2m
        labels:
          severity: page
        annotations:
          summary: "Git data plane burning 99.95% error budget at 14.4x rate"
```

## Tiered Support Model and Escalation

Clear ownership prevents incidents from bouncing between infrastructure, security, and application teams:

- **Tier 1 (Developer Self-Service & Service Desk)**: Token/SSH key resets, branch-protection questions, runner cache clears, and onboarding. Handled via documented runbooks and automated ChatOps bots.
- **Tier 2 (Platform SRE)**: Repository lockups (`*.lock` files left by killed processes), PostgreSQL connection pool saturation, storage failover, and bad server-side hooks. Requires shell/admin access to the forge and familiarity with [DR planning](../08-ha-and-dr/04-dr-planning.md).
- **Tier 3 (Vendor / Upstream Engineering)**: Git C-level memory corruption, filesystem/NFS locking bugs, and zero-day CVEs in the forge or OpenSSH.

> [!TIP]
> Negotiate explicit Severity-1 response SLAs (typically 15–30 minutes 24x7) with your VCS vendor *before* signing an enterprise contract, and verify whether custom server-side hooks or unsupported kernel versions void that SLA.

## Automated Diagnostic Capture

During a live outage, Tier 2 responders lose critical minutes gathering state manually. Maintain a read-only diagnostic script that captures repository health, active Git processes, and database locks without leaking source code or secrets:

```bash
#!/usr/bin/env bash
set -euo pipefail

OUT="/tmp/vcs-diag-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"

# 1. Active Git pack/upload processes and memory pressure
ps -eo pid,ppid,user,%cpu,%mem,etime,args | grep -E 'git-(upload|receive)-pack|git-pack-objects' > "$OUT/git_procs.txt" || true
free -m > "$OUT/memory.txt"
df -h > "$OUT/disk.txt"

# 2. Sample repository object & packfile health (pass repo path as $1 if known)
if [ "${1:-}" != "" ] && [ -d "$1" ]; then
  git -C "$1" count-objects -vH > "$OUT/count_objects.txt"
  find "$1/refs" -name '*.lock' > "$OUT/stale_locks.txt" || true
fi

# 3. Socket queue depth on SSH (22) and HTTPS (443)
ss -ltn '( sport = :22 or sport = :443 )' > "$OUT/sockets.txt"

tar -czf "${OUT}.tar.gz" -C /tmp "$(basename "$OUT")"
echo "Diagnostic bundle written to ${OUT}.tar.gz"
```

## Failure Modes in VCS Support Operations

- **Bot traffic masking human outages**: A misconfigured CI job hitting `429 Too Many Requests` or `500` in a tight loop can skew error-rate SLIs and trigger false pages—or conversely, high-volume healthy CI polling can dilute a 100% failure rate on human SSH pushes. Partition SLIs by `actor_type` (`human` vs `ci`) and `protocol` (`ssh` vs `https`).
- **Stale `.lock` files blocking all pushes**: If a `git-receive-pack` process is OOM-killed mid-transaction, `packed-refs.lock` or `refs/heads/main.lock` can remain on disk and block every subsequent push to that repository. Include stale-lock age checks in Tier 2 runbooks.
- **Unverified vendor SLA exclusions**: Many commercial SLAs exclude "force majeure" or "misconfigured client scripts" and credit only a fraction of monthly fees rather than covering lost engineering hours. Treat vendor SLAs as a minimum floor and pair them with internal HA/DR architecture.
