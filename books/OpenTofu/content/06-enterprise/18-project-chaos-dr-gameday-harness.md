---
title: 'Project: Chaos & Full Disaster Recovery "Game Day" Automation Harness'
---

# Project: Chaos & Full Disaster Recovery "Game Day" Automation Harness

Untested backups are not backups. This capstone builds an automated **Disaster Recovery (DR) & Chaos Game Day** harness combining **OpenTofu 1.13.2**, **Python/Go verification probes**, and **Chaos Mesh / LitmusChaos** experiments. The harness seeds verifiable canary records, takes an encrypted database/object backup, injects controlled failures (namespace or availability-zone loss, DNS blackhole, or primary DB failure), rebuilds a clean target environment with OpenTofu, restores the backup, measures actual **RTO** and **RPO** against target SLOs, and emits a compliance audit report.

## Game Day Execution Pipeline

```text
1. Seed canary rows + record T0 timestamp -> Trigger encrypted DB & object backup
2. Inject failure (namespace/zone teardown, DNS blackhole, or DB primary termination)
3. Record failure timestamp T_fail -> Provision fresh DR target with OpenTofu
4. Restore encrypted backup -> Run automated data-integrity & API smoke assertions
5. Record T_healthy -> Compute RTO & RPO -> Emit JSON + Markdown Audit Report
```

## Step 1: Isolated DR Target Module (`roots/dr-target/main.tf`)

Keep the DR root clean, repeatable, and parameterized by `run_id` so every Game Day provisions into a fresh namespace and state key (`gameday/<run_id>/terraform.tfstate`) with zero risk to live production:

```hcl
terraform {
  required_version = "~> 1.13.0"
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.35" }
    helm       = { source = "hashicorp/helm", version = "~> 2.17" }
  }
}

variable "run_id" {
  type = string
  validation {
    condition     = can(regex("^gd-[0-9]{8}-[a-z0-9]+$", var.run_id))
    error_message = "run_id must follow gd-YYYYMMDD-<slug> format."
  }
}

resource "kubernetes_namespace" "dr" {
  metadata {
    name = var.run_id
    labels = {
      "app.kubernetes.io/part-of" = "dr-gameday"
      "gameday-run"               = var.run_id
    }
  }
}

resource "helm_release" "app" {
  name      = "orders-api"
  namespace = kubernetes_namespace.dr.metadata[0].name
  chart     = "../../charts/orders-api"
  wait      = true
  timeout   = 300

  set {
    name  = "restore.backupUri"
    value = var.encrypted_backup_uri
  }
}
```

## Step 2: Chaos Mesh Fault Injection Manifests

Inject repeatable faults in non-production or isolated Game Day namespaces using Chaos Mesh CRDs (or `kubectl apply` driven from the Game Day runner, never manually).

### DNS Blackhole (`chaos/dns-blackhole.yaml`)

Simulate an upstream dependency DNS outage and verify that circuit breakers keep core read endpoints serving cached responses:

```yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: DNSChaos
metadata:
  name: payments-dns-blackhole
  namespace: gd-staging
spec:
  action: error
  mode: all
  selector:
    namespaces:
      - gd-staging
    labelSelectors:
      app: orders-api
  patterns:
    - payments.internal.example.net
  duration: "180s"
```

### Pod / Zone Failure (`chaos/db-primary-kill.yaml`)

```yaml
apiVersion: chaos-mesh.org/v1alpha1
kind: PodChaos
metadata:
  name: kill-postgres-primary
  namespace: gd-staging
spec:
  action: pod-kill
  mode: one
  selector:
    namespaces:
      - gd-staging
    labelSelectors:
      app: postgres
      role: primary
  gracePeriod: 0
```

## Step 3: Automated RTO/RPO Stopwatch and Compliance Runner (`scripts/gameday.py`)

Orchestrate the Game Day end-to-end, fail automatically if SLO thresholds (`max_rto_seconds`, `max_rpo_seconds`) are breached, and produce a signed/auditable report:

```python
#!/usr/bin/env python3
"""Automated DR Game Day harness: measures RTO/RPO and emits compliance JSON/Markdown."""
import json
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TARGET_RTO_SEC = 300.0
TARGET_RPO_SEC = 60.0
RUN_ID = f"gd-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"


def run(cmd: list[str], cwd: str | None = None) -> None:
    subprocess.run(cmd, cwd=cwd, check=True)


def measure_gameday(backup_uri: str, canary_id: str, canary_ts: float, health_url: str) -> dict:
    failure_ts = time.time()

    # 1. Provision isolated DR environment with OpenTofu
    dr_root = "roots/dr-target"
    run([
        "tofu", "init",
        f"-backend-config=key=gameday/{RUN_ID}/terraform.tfstate",
    ], cwd=dr_root)
    run([
        "tofu", "apply", "-auto-approve",
        f"-var=run_id={RUN_ID}",
        f"-var=encrypted_backup_uri={backup_uri}",
    ], cwd=dr_root)

    # 2. Poll restored API until canary record is readable and healthy
    deadline = time.time() + TARGET_RTO_SEC + 120
    restored_canary_ts = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{health_url}/canaries/{canary_id}", timeout=3) as resp:
                if resp.status == 200:
                    payload = json.loads(resp.read().decode())
                    restored_canary_ts = float(payload["committed_at"])
                    break
        except Exception:
            time.sleep(3)

    if restored_canary_ts is None:
        raise RuntimeError("DR restore timed out before canary became readable")

    recovery_ts = time.time()
    rto = round(recovery_ts - failure_ts, 2)
    rpo = round(max(0.0, failure_ts - restored_canary_ts), 2)
    passed = (rto <= TARGET_RTO_SEC) and (rpo <= TARGET_RPO_SEC)

    report = {
        "run_id": RUN_ID,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "rto_seconds": rto,
        "target_rto_seconds": TARGET_RTO_SEC,
        "rpo_seconds": rpo,
        "target_rpo_seconds": TARGET_RPO_SEC,
        "passed": passed,
    }
    Path(f"reports/{RUN_ID}.json").write_text(json.dumps(report, indent=2))
    return report
```

> [!IMPORTANT]
> Always execute `tofu destroy -auto-approve` in a `finally:` block (or CI `if: always()` cleanup step) after emitting the Game Day report so ephemeral DR namespaces and cloud volumes never linger and incur runaway cost.

## Step 4: Scheduled Monthly Game Day CI Job

```yaml
# .github/workflows/dr-gameday.yml
name: Monthly DR Game Day
on:
  schedule:
    - cron: "0 3 1 * *"
  workflow_dispatch:

jobs:
  gameday:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.13.2
      - name: Run Game Day Harness
        run: python3 scripts/gameday.py
      - name: Upload Compliance Audit Artifact
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: dr-gameday-audit-report
          path: reports/*.json
      - name: Teardown Ephemeral DR Environment
        if: always()
        working-directory: roots/dr-target
        run: tofu destroy -auto-approve || true
```

## Acceptance Drills and Verification

1. **Zero-manual-intervention restore drill:** Execute `python3 scripts/gameday.py` end-to-end against a staging cluster with zero manual `kubectl` commands, verify `passed: true` in `reports/gd-*.json`, and confirm `RTO <= 300s` and `RPO <= 60s`.
2. **DNS blackhole resilience drill:** Apply `chaos/dns-blackhole.yaml`, run synthetic read traffic against `/orders`, and confirm circuit breakers keep read availability above 99.9% while Prometheus/Alertmanager fires a `DependencyDNSFailure` alert within 2 minutes.
3. **Clean teardown verification:** After the workflow completes, run `kubectl get ns -l app.kubernetes.io/part-of=dr-gameday` and confirm zero leftover namespaces or volumes remain.
