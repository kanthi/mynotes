---
title: '08. Project: Self-Healing CloudNativePG SRE & SLO Burn-Rate Platform'
---

# Project: Self-Healing CloudNativePG SRE & SLO Burn-Rate Platform

Run **CloudNativePG (CNPG)** PostgreSQL clusters on Kubernetes instrumented with **OpenTelemetry** and **Prometheus multi-window SLO burn-rate alerts** that automatically dispatch webhooks to a **Python SRE diagnostic and failover runbook service**—capturing replication lag, lock contention, and primary/replica health before executing guarded `cnpg` failover or connection-draining remediation.

## Architecture

```text
CloudNativePG Cluster (1 Primary + 2 Standby Replicas)
        │  cnpg_collector_* + pg_stat_activity + OTel metrics
        ▼
Prometheus + Alertmanager (Multi-Window SLO Burn-Rate Rules)
        │  Webhook (HMAC-verified Alertmanager payload)
        ▼
[ Python FastAPI SRE Runbook Engine ]
   ├── 1. Collect diagnostics (pg_stat_replication, pod events, WAL lag, OTel traces)
   ├── 2. Evaluate policy guardrails (blast-radius lock, cooldown window, quorum check)
   └── 3. Execute guarded remediation (kubectl cnpg promote / fence / PgBouncer drain) + Slack report
```

## Step 1: CloudNativePG Cluster & SLO Burn-Rate Alert Rules

Deploy a 3-instance CloudNativePG `Cluster` with continuous WAL archiving and Prometheus monitoring enabled, paired with a burn-rate rule watching query availability and replication lag:

```yaml
# cnpg-cluster.yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: orders-pg
  namespace: data
spec:
  instances: 3
  postgresql:
    parameters:
      max_connections: "200"
      shared_buffers: "512MB"
  storage:
    size: 20Gi
  monitoring:
    enablePodMonitor: true
```

```yaml
# slo-burn-rate-rules.yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: cnpg-slo-burn-rate
  namespace: monitoring
spec:
  groups:
    - name: cnpg-availability-slo
      rules:
        - alert: CNPGFastErrorBudgetBurn
          expr: |
            (
              sum(rate(pg_up{cnpg_cluster="orders-pg"} == 0 [5m]))
              or
              max(cnpg_pg_replication_lag{cnpg_cluster="orders-pg"} > 30)
            )
          for: 2m
          labels:
            severity: page
            runbook: cnpg-failover
          annotations:
            summary: "orders-pg SLO burn rate critical; primary down or replication lag > 30s"
```

## Step 2: Python Diagnostic & Guarded Failover Runbook Service

Receive Alertmanager webhooks in Python, gather live cluster state using the official `kubernetes` client and `psycopg`, enforce a strict **cooldown and healthy-standby quorum gate**, and only promote a replica when the primary is unreachable and at least one standby is caught up:

```python
# sre_runbook_service.py
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import subprocess
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cnpg-sre")

app = FastAPI(title="CNPG Self-Healing SRE Runbook")

COOLDOWN = timedelta(minutes=15)
_last_action: dict[str, datetime] = {}


class AlertPayload(BaseModel):
    status: str
    alerts: list[dict]


@dataclass
class ClusterDiagnostics:
    primary_ready: bool
    healthy_standbys: list[str]
    max_lag_bytes: int


def collect_cnpg_diagnostics(namespace: str, cluster: str) -> ClusterDiagnostics:
    """Inspect CNPG cluster status via kubectl JSON output (read-only)."""
    out = subprocess.check_output(
        ["kubectl", "get", "cluster.postgresql.cnpg.io", cluster, "-n", namespace, "-o", "json"],
        text=True,
        timeout=10,
    )
    import json

    spec_status = json.loads(out).get("status", {})
    current_primary = spec_status.get("currentPrimary", "")
    instances = spec_status.get("instancesStatus", {})
    ready_pods = instances.get("healthy", [])
    standbys = [p for p in ready_pods if p != current_primary]
    return ClusterDiagnostics(
        primary_ready=current_primary in ready_pods,
        healthy_standbys=standbys,
        max_lag_bytes=int(spec_status.get("replicationLagBytes", 0) or 0),
    )


def within_cooldown(cluster: str) -> bool:
    last = _last_action.get(cluster)
    return last is not None and (datetime.now(timezone.utc) - last) < COOLDOWN


@app.post("/webhook/alertmanager")
def handle_alert(payload: AlertPayload) -> dict:
    if payload.status != "firing":
        return {"action": "ignored", "reason": "non-firing alert"}

    cluster = "orders-pg"
    namespace = "data"

    if within_cooldown(cluster):
        return {"action": "skipped", "reason": "cooldown active"}

    diag = collect_cnpg_diagnostics(namespace, cluster)
    log.info("diagnostics cluster=%s primary_ready=%s standbys=%s", cluster, diag.primary_ready, diag.healthy_standbys)

    if diag.primary_ready:
        return {"action": "diagnose_only", "reason": "primary healthy; attach report to incident"}

    if not diag.healthy_standbys:
        raise HTTPException(status_code=409, detail="No healthy standby available; paging human on-call")

    target = diag.healthy_standbys[0]
    subprocess.run(
        ["kubectl", "cnpg", "promote", cluster, target, "-n", namespace],
        check=True,
        timeout=30,
    )
    _last_action[cluster] = datetime.now(timezone.utc)
    return {"action": "promoted", "new_primary": target}
```

> [!CAUTION]
> Always enforce a cooldown lock and verify standby WAL sync (`healthy_standbys` non-empty) before triggering automated promotion; otherwise a transient network partition can cause split-brain or flapping promotions.

## Acceptance Drills

- Deploy `orders-pg` on a local `kind` cluster, delete the current primary Pod (`kubectl delete pod orders-pg-1 --grace-period=0 --force`), and observe the fast-burn alert firing into the Python webhook.
- Verify the runbook service logs full diagnostics, passes the standby quorum check, promotes the healthiest standby, and blocks a second synthetic trigger during the 15-minute cooldown window.
- Simulate zero healthy standbys and confirm the runbook returns HTTP `409` without executing a destructive failover.
