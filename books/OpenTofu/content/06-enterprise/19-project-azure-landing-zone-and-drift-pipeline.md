---
title: 'Project: Azure Landing Zone & Scheduled Drift-Detection Pipeline'
---

# Project: Azure Landing Zone & Scheduled Drift-Detection Pipeline

Enterprise Azure environments accumulate configuration drift rapidly: an engineer opens an NSG port during an incident, a subscription owner deletes a diagnostic setting, or an Azure Policy `Modify` assignment alters resource tags behind OpenTofu's back. An Azure Landing Zone (ALZ) paired with a scheduled drift-detection pipeline establishes a clear boundary between platform governance and application workloads while surfacing out-of-band changes within hours rather than months.

## Landing Zone Architecture and State Isolation

Splitting the landing zone by blast radius and rate of change prevents a routine spoke-network change from locking the root Management Group state. Each layer authenticates via Microsoft Entra ID Workload Identity Federation (OIDC) from GitHub Actions, eliminating stored client secrets.

```text
azure-landing-zone/
├── .github/
│   └── workflows/
│       └── drift-detect.yml
├── stacks/
│   ├── 01-management-groups/
│   │   ├── versions.tf
│   │   └── main.tf
│   ├── 02-hub-network/
│   │   ├── versions.tf
│   │   └── main.tf
│   └── 03-subscription-vending/
│       ├── versions.tf
│       └── main.tf
└── scripts/
    └── classify_drift.py
```

## OIDC Backend and Client-Side State Encryption

The `azurerm` backend supports native Entra ID authentication (`use_azuread_auth = true`) and OIDC token exchange (`use_oidc = true`). Layering OpenTofu's `encryption` block on top ensures that state blobs stored in Azure Storage remain encrypted with a key managed outside the storage account's RBAC plane.

```hcl
# stacks/01-management-groups/versions.tf
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.20"
    }
  }

  backend "azurerm" {
    resource_group_name  = "rg-platform-tfstate-prod"
    storage_account_name = "stplatformtfstateprod"
    container_name       = "tfstate"
    key                  = "alz/management-groups.tfstate"
    use_azuread_auth     = true
    use_oidc             = true
  }

  encryption {
    key_provider "pbkdf2" "state_key" {
      passphrase = var.state_encryption_passphrase
    }

    method "aes_gcm" "state" {
      keys = key_provider.pbkdf2.state_key
    }

    state {
      method   = method.aes_gcm.state
      enforced = true
    }

    plan {
      method   = method.aes_gcm.state
      enforced = true
    }
  }
}

provider "azurerm" {
  features {}
  use_oidc = true
}
```

> [!IMPORTANT]
> Grant the OIDC service principal `Storage Blob Data Contributor` on the state container rather than sharing Storage Account access keys. Disable Shared Key access (`shared_access_key_enabled = false`) on the state Storage Account so all reads and writes are audited in Entra ID logs.

## Management Groups, Policy Guardrails, and Hub Networking

The Management Group hierarchy separates `Platform` (Connectivity, Identity, Management) from `LandingZones` (Corp, Online) and attaches baseline Azure Policy assignments at the root of each branch.

```hcl
# stacks/01-management-groups/main.tf
variable "state_encryption_passphrase" {
  type      = string
  sensitive = true
  ephemeral = true
}

data "azurerm_client_config" "current" {}

resource "azurerm_management_group" "org_root" {
  name         = "mg-org-root"
  display_name = "Organization Root"
}

resource "azurerm_management_group" "platform" {
  name                       = "mg-platform"
  display_name               = "Platform"
  parent_management_group_id = azurerm_management_group.org_root.id
}

resource "azurerm_management_group" "landing_zones" {
  name                       = "mg-landing-zones"
  display_name               = "Landing Zones"
  parent_management_group_id = azurerm_management_group.org_root.id
}

data "azurerm_policy_definition" "allowed_locations" {
  display_name = "Allowed locations"
}

resource "azurerm_management_group_policy_assignment" "allowed_locations" {
  name                 = "enforce-allowed-locations"
  policy_definition_id = data.azurerm_policy_definition.allowed_locations.id
  management_group_id  = azurerm_management_group.landing_zones.id

  parameters = jsonencode({
    listOfAllowedLocations = {
      value = ["eastus2", "centralus"]
    }
  })
}
```

In `02-hub-network`, the central Virtual Network hosts Azure Firewall and shared DNS resolvers, with `lifecycle.ignore_changes` protecting tags injected asynchronously by Azure Policy so the drift pipeline does not page engineers over benign metadata.

```hcl
# stacks/02-hub-network/main.tf
resource "azurerm_resource_group" "hub" {
  name     = "rg-hub-connectivity-eastus2"
  location = "eastus2"

  lifecycle {
    ignore_changes = [
      tags["PolicyManagedTimestamp"],
    ]
  }
}

resource "azurerm_virtual_network" "hub" {
  name                = "vnet-hub-eastus2"
  location            = azurerm_resource_group.hub.location
  resource_group_name = azurerm_resource_group.hub.name
  address_space       = ["10.100.0.0/16"]
}

resource "azurerm_subnet" "firewall" {
  name                 = "AzureFirewallSubnet"
  resource_group_name  = azurerm_resource_group.hub.name
  virtual_network_name = azurerm_virtual_network.hub.name
  address_prefixes     = ["10.100.1.0/26"]
}

resource "azurerm_subnet" "bastion" {
  name                 = "AzureBastionSubnet"
  resource_group_name  = azurerm_resource_group.hub.name
  virtual_network_name = azurerm_virtual_network.hub.name
  address_prefixes     = ["10.100.2.0/26"]
}
```

## Scheduled Drift-Detection Pipeline

The drift pipeline relies on `tofu plan -detailed-exitcode`:
- Exit code `0`: Infrastructure matches state and configuration.
- Exit code `1`: Configuration, authentication, or provider error.
- Exit code `2`: Drift detected; non-empty plan generated.

Because `tofu plan` acquires a blob lease on the `.tfstate` file, scheduled runs must set `-lock-timeout=5m` and run with `fail-fast: false` across the stack matrix so a transient lock in one stack does not cancel drift checks for the remaining stacks.

```yaml
# .github/workflows/drift-detect.yml
name: Scheduled ALZ Drift Detection

on:
  schedule:
    - cron: "0 */6 * * *"
  workflow_dispatch:

permissions:
  id-token: write
  contents: read
  issues: write

jobs:
  detect-drift:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        stack:
          - 01-management-groups
          - 02-hub-network
          - 03-subscription-vending

    steps:
      - uses: actions/checkout@v4

      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.10.0

      - name: Run OpenTofu Drift Plan
        id: plan
        working-directory: stacks/${{ matrix.stack }}
        env:
          ARM_CLIENT_ID: ${{ vars.AZURE_CLIENT_ID }}
          ARM_TENANT_ID: ${{ vars.AZURE_TENANT_ID }}
          ARM_SUBSCRIPTION_ID: ${{ vars.AZURE_SUBSCRIPTION_ID }}
          ARM_USE_OIDC: "true"
          TF_VAR_state_encryption_passphrase: ${{ secrets.TF_STATE_PASSPHRASE }}
        run: |
          tofu init -input=false
          set +e
          tofu plan -detailed-exitcode -input=false -lock-timeout=5m -out=drift.tfplan
          EXIT_CODE=$?
          set -e
          echo "exit_code=${EXIT_CODE}" >> "$GITHUB_OUTPUT"

          if [ "$EXIT_CODE" -eq 2 ]; then
            tofu show -json drift.tfplan > drift.json
            python3 ../../scripts/classify_drift.py drift.json "${{ matrix.stack }}" > drift-summary.md
          elif [ "$EXIT_CODE" -eq 1 ]; then
            echo "OpenTofu plan errored for ${{ matrix.stack }}" >&2
            exit 1
          fi

      - name: Open or Update Drift Issue
        if: steps.plan.outputs.exit_code == '2'
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const summary = fs.readFileSync(`stacks/${{ matrix.stack }}/drift-summary.md`, 'utf8');
            const title = `[Drift] ${{ matrix.stack }}`;
            const issues = await github.rest.issues.listForRepo({
              owner: context.repo.owner,
              repo: context.repo.repo,
              state: 'open',
              labels: 'infra-drift'
            });
            const existing = issues.data.find(i => i.title === title);
            if (existing) {
              await github.rest.issues.createComment({
                owner: context.repo.owner,
                repo: context.repo.repo,
                issue_number: existing.number,
                body: summary
              });
            } else {
              await github.rest.issues.create({
                owner: context.repo.owner,
                repo: context.repo.repo,
                title,
                labels: ['infra-drift'],
                body: summary
              });
            }
```

### Classifying Drift Severity from Plan JSON

Raw `tofu plan` text output is noisy for triage. Parsing `tofu show -json drift.tfplan` lets the pipeline classify changes by resource type—flagging `azurerm_network_security_rule`, `azurerm_role_assignment`, or `azurerm_management_group_policy_assignment` as high-severity security drift.

```python
# scripts/classify_drift.py
import json
import sys

HIGH_RISK_TYPES = {
    "azurerm_network_security_rule",
    "azurerm_network_security_group",
    "azurerm_role_assignment",
    "azurerm_management_group_policy_assignment",
    "azurerm_firewall_policy_rule_collection_group",
}


def main() -> None:
    plan_path, stack_name = sys.argv[1], sys.argv[2]
    with open(plan_path, encoding="utf-8") as fh:
        plan = json.load(fh)

    changes = [
        rc for rc in plan.get("resource_changes", [])
        if rc["change"]["actions"] != ["no-op"]
    ]

    print(f"### Drift Report: `{stack_name}`\n")
    print(f"Detected **{len(changes)}** drifted resource(s).\n")
    print("| Severity | Address | Actions |")
    print("| :--- | :--- | :--- |")

    for rc in changes:
        severity = "HIGH" if rc["type"] in HIGH_RISK_TYPES else "NORMAL"
        actions = ", ".join(rc["change"]["actions"])
        print(f"| {severity} | `{rc['address']}` | `{actions}` |")


if __name__ == "__main__":
    main()
```

> [!WARNING]
> Never store or upload the raw `drift.tfplan` or `drift.json` file as a public GitHub Actions artifact if your configuration touches sensitive attributes. Even with state encryption enabled, `tofu show -json` outputs plaintext plan values to stdout unless attributes are marked `sensitive = true` or `ephemeral`.

## Failure Modes and ARM Throttling Controls

| Failure Mode | Symptom | Resolution |
| :--- | :--- | :--- |
| Azure ARM 429 Too Many Requests | Scheduled matrix triggers concurrent `plan` calls across dozens of subscriptions | Reduce `-parallelism=5` on `tofu plan` and stagger cron schedules per landing zone tier |
| False-positive policy drift | Azure Policy `Modify` adds tags after `apply`, triggering exit code `2` every 6 hours | Add targeted `lifecycle { ignore_changes = [...] }` entries for policy-managed attributes |
| OIDC token expiration | Large subscription vending runs exceed default token lifetime | Split landing zones into smaller state boundaries; avoid monolithic root modules |
| Stale blob lease lock | Cancelled CI run leaves `.tfstate` leased in Azure Storage | Wait for the 60-second Azure Storage lease TTL or break the lease via `az storage blob lease break` after confirming no active pipeline |

For additional patterns on policy-as-code gating and multi-environment CI/CD workflows, see [CI/CD and GitOps](13-cicd-gitops.md) and [Project: Drift Detection and Policy-as-Code](17-project-drift-detection-and-policy-as-code.md).
