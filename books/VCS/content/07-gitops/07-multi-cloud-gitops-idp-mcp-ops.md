---
title: 'Project: Multi-Cloud GitOps IDP with MCP Ops Agents'
---

# Project: Multi-Cloud GitOps IDP with MCP Ops Agents

Build a multi-cloud **Internal Developer Platform (IDP)** that provisions **AWS EKS** and **Azure AKS** clusters through modular Terraform / OpenTofu configurations gated by **Checkov**, **TFLint**, and **tfsec**, bootstraps workloads with **Argo CD** (`ApplicationSet`), and exposes cluster sync state and firing alerts through a **read-only Model Context Protocol (MCP) ops server** in Python or Go so an AI ops agent can safely triage platform incidents.

## Platform Architecture

```text
Git PR (infra/modules/{eks,aks})
   ├── CI Static Gates: tflint -> tfsec -> checkov -> plan
   ├── Provisioned Clusters: AWS EKS + Azure AKS (OIDC / Workload Identity)
   └── GitOps Control Plane: Argo CD ApplicationSet (hub-and-spoke clusters)
                                     │
                                     ▼  Read-Only Token / RBAC
[ Read-Only MCP Ops Server (Python FastMCP / Go MCP SDK) ]
   ├── Tool: get_argocd_sync_status(app, cluster)
   ├── Tool: get_cluster_alerts(severity)
   └── Tool: diff_out_of_sync_resources(app)   <-- read-only; zero mutating verbs
```

## Step 1: Modular Multi-Cloud IaC & Static Security Gate

Keep shared cluster contracts consistent across `modules/eks-cluster/` and `modules/aks-cluster/` so platform consumers pass the same high-level inputs (`cluster_name`, `kubernetes_version`, `node_pools`, `oidc_enabled`), while CI enforces static analysis before `plan` or `apply`:

```yaml
# .github/workflows/iac-security-gate.yml
name: Multi-Cloud IaC Gate
on:
  pull_request:
    paths: ["infra/**"]

jobs:
  static-analysis:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: terraform-linters/setup-tflint@v4
      - run: tflint --init && tflint --recursive
      - uses: aquasecurity/tfsec-action@v1.0.3
        with:
          working_directory: infra
          soft_fail: false
      - uses: bridgecrewio/checkov-action@v12
        with:
          directory: infra
          framework: terraform
          soft_fail: false
```

```hcl
# infra/.tflint.hcl
plugin "aws" {
  enabled = true
  version = "0.35.0"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}

plugin "azurerm" {
  enabled = true
  version = "0.27.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}
```

> [!IMPORTANT]
> Never grant the Argo CD cluster-bootstrap pipeline or the MCP server cluster-admin write credentials in the same identity. Separate the provisioning role (used only on protected `main` merges) from the read-only observability identity used by ops agents.

## Step 2: Multi-Cluster Argo CD `ApplicationSet`

Register both EKS and AKS spokes in Argo CD with cluster labels (`cloud=aws`, `cloud=azure`, `env=prod`) and roll out platform add-ons across clouds via a Cluster Generator:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: platform-baseline
  namespace: argocd
spec:
  generators:
    - clusters:
        selector:
          matchExpressions:
            - key: env
              operator: In
              values: ["staging", "prod"]
  template:
    metadata:
      name: '{{name}}-baseline'
    spec:
      project: platform
      source:
        repoURL: https://github.com/org/platform-gitops.git
        targetRevision: HEAD
        path: 'charts/baseline/{{metadata.labels.cloud}}'
      destination:
        server: '{{server}}'
        namespace: platform-system
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
```

## Step 3: Read-Only Python MCP Ops Server

Expose strictly read-only Argo CD and Alertmanager queries to an AI ops client over MCP `stdio` or Streamable HTTP. Reject any mutating verb and cap response sizes:

```python
# mcp_ops_server.py
import os
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("gitops-readonly-ops")
ARGOCD_URL = os.environ["ARGOCD_SERVER_URL"]
ARGOCD_TOKEN = os.environ["ARGOCD_READONLY_TOKEN"]
ALERTMANAGER_URL = os.environ["ALERTMANAGER_URL"]

@mcp.tool()
async def get_argocd_sync_status(app_name: str) -> dict:
    """Return read-only sync status, health, and target revision for an Argo CD Application."""
    headers = {"Authorization": f"Bearer {ARGOCD_TOKEN}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{ARGOCD_URL}/api/v1/applications/{app_name}", headers=headers)
        resp.raise_for_status()
        data = resp.json()
    status = data.get("status", {})
    return {
        "app": app_name,
        "sync": status.get("sync", {}).get("status"),
        "health": status.get("health", {}).get("status"),
        "revision": status.get("sync", {}).get("revision"),
        "conditions": status.get("conditions", [])[:10],
    }

@mcp.tool()
async def get_firing_alerts(severity: str = "critical") -> list[dict]:
    """List active Alertmanager alerts filtered by severity."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{ALERTMANAGER_URL}/api/v2/alerts", params={"active": "true"})
        resp.raise_for_status()
        alerts = resp.json()
    return [
        {
            "alertname": a["labels"].get("alertname"),
            "cluster": a["labels"].get("cluster"),
            "summary": a["annotations"].get("summary"),
        }
        for a in alerts
        if a["labels"].get("severity") == severity
    ][:25]

if __name__ == "__main__":
    mcp.run()
```

## Acceptance Drills

- Introduce an unencrypted storage account or `0.0.0.0/0` SSH ingress in an AKS/EKS module PR and verify `tflint`, `tfsec`, and `checkov` fail CI with the exact rule ID before `plan` runs.
- Manually scale a workload or edit a `ConfigMap` in one spoke cluster so Argo CD reports `OutOfSync`, query `get_argocd_sync_status` from an MCP client, and verify the agent reports the exact revision mismatch without being able to trigger `sync` or `delete`.
- Confirm the Argo CD token assigned to the MCP server only holds `p, role:readonly, applications, get, */*, allow` in `argocd-rbac-cm`.
