---
title: 'Project: Azure Landing Zone & Scheduled Drift-Detection Pipeline'
---

# Project: Azure Landing Zone & Scheduled Drift-Detection Pipeline

Build an enterprise **Azure Landing Zone** in OpenTofu/Terraform using modular **hub-and-spoke Virtual Networks**, private **Azure Kubernetes Service (AKS)** clusters, remote state locking in **Azure Blob Storage** (`use_azuread_auth = true`), **Azure Policy** guardrails, and a scheduled **GitHub Actions** drift-detection workflow using OIDC federated credentials.

## Architecture and Root Layout

Separate shared networking and governance from workload AKS clusters so platform teams can iterate on spokes without risking hub transit or policy bindings:

```text
azure-landing-zone/
├── .github/workflows/
│   ├── pr-plan.yml
│   └── drift-check.yml
├── modules/
│   ├── hub-vnet/           # Hub VNet, Azure Firewall / Bastion subnets, DNS private resolver
│   ├── spoke-aks/          # Spoke VNet peering, private AKS, UDRs, Log Analytics
│   └── policy-baseline/    # Azure Policy assignments (allowed locations, AKS Pod Security)
└── roots/
    ├── 01-hub-network/
    ├── 02-governance-policy/
    └── 03-aks-spoke-prod/
```

## Step 1: Remote State Locking with Entra ID (`azurerm` Backend)

Avoid storage account access keys in pipelines. Authenticate with GitHub OIDC (`ARM_USE_OIDC=true`) and enable blob lease locking on a versioned Azure Storage container:

```hcl
# roots/03-aks-spoke-prod/backend.tf
terraform {
  required_version = "~> 1.13.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.20"
    }
  }

  backend "azurerm" {
    resource_group_name  = "rg-platform-tfstate"
    storage_account_name = "stplatformtfstate01"
    container_name       = "tfstate"
    key                  = "aks-spoke-prod.tfstate"
    use_azuread_auth     = true
    use_oidc             = true
  }
}
```

## Step 2: Hub-and-Spoke VNet Peering & Private AKS Module

Connect the AKS spoke VNet to the hub VNet bidirectionally, attach a custom route table forcing egress through the hub firewall, and provision AKS with Entra ID RBAC and Azure CNI Overlay:

```hcl
# modules/spoke-aks/main.tf
resource "azurerm_virtual_network" "spoke" {
  name                = "vnet-${var.name}"
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = [var.vnet_cidr]
}

resource "azurerm_subnet" "aks_nodes" {
  name                 = "snet-aks-nodes"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.spoke.name
  address_prefixes     = [var.aks_subnet_cidr]
}

resource "azurerm_virtual_network_peering" "spoke_to_hub" {
  name                         = "peer-${var.name}-to-hub"
  resource_group_name          = var.resource_group_name
  virtual_network_name         = azurerm_virtual_network.spoke.name
  remote_virtual_network_id    = var.hub_vnet_id
  allow_forwarded_traffic      = true
  allow_gateway_transit        = false
  use_remote_gateways          = var.use_remote_gateways
}

resource "azurerm_kubernetes_cluster" "this" {
  name                    = "aks-${var.name}"
  location                = var.location
  resource_group_name     = var.resource_group_name
  dns_prefix              = var.name
  private_cluster_enabled = true
  oidc_issuer_enabled     = true
  workload_identity_enabled = true

  default_node_pool {
    name           = "system"
    vm_size        = "Standard_D4s_v5"
    vnet_subnet_id = azurerm_subnet.aks_nodes.id
    node_count     = 2
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "cilium"
    ebpf_data_plane     = "cilium"
  }

  identity {
    type = "SystemAssigned"
  }
}
```

## Step 3: Azure Policy Guardrails

Enforce preventative guardrails directly in Azure Resource Manager so even portal or CLI changes cannot bypass region, tagging, or AKS security policies:

```hcl
# modules/policy-baseline/main.tf
resource "azurerm_management_group_policy_assignment" "allowed_locations" {
  name                 = "deny-unapproved-regions"
  management_group_id  = var.landing_zones_mg_id
  policy_definition_id = "/providers/Microsoft.Authorization/policyDefinitions/e56962a6-4747-49cd-b67b-bf8b01975c4c"
  display_name         = "Allow only approved Azure regions"

  parameters = jsonencode({
    listOfAllowedLocations = {
      value = var.allowed_locations
    }
  })
}
```

## Step 4: Scheduled GitHub Actions Drift Check

Use a dedicated **Reader** service principal (federated via GitHub OIDC) to run `tofu plan -detailed-exitcode` every 6 hours across all roots, opening an issue whenever out-of-band console edits cause exit code `2`:

```yaml
# .github/workflows/drift-check.yml
name: Azure Landing Zone Drift Check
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
        root: [roots/01-hub-network, roots/02-governance-policy, roots/03-aks-spoke-prod]
    env:
      ARM_CLIENT_ID: ${{ vars.AZURE_READER_CLIENT_ID }}
      ARM_TENANT_ID: ${{ vars.AZURE_TENANT_ID }}
      ARM_SUBSCRIPTION_ID: ${{ vars.AZURE_SUBSCRIPTION_ID }}
      ARM_USE_OIDC: "true"
    steps:
      - uses: actions/checkout@v4
      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.13.2
      - name: Run Read-Only Plan
        id: plan
        working-directory: ${{ matrix.root }}
        run: |
          tofu init -lockfile=readonly
          set +e
          tofu plan -detailed-exitcode -lock=false -no-color > drift.txt 2>&1
          code=$?
          set -e
          echo "exit_code=$code" >> "$GITHUB_OUTPUT"
          if [ "$code" -eq 1 ]; then
            cat drift.txt
            exit 1
          fi
      - name: Flag Drift in GitHub Issues
        if: steps.plan.outputs.exit_code == '2'
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const diff = fs.readFileSync('${{ matrix.root }}/drift.txt', 'utf8').slice(0, 55000);
            await github.rest.issues.create({
              owner: context.repo.owner,
              repo: context.repo.repo,
              title: `[AZURE DRIFT] ${{ matrix.root }}`,
              labels: ['drift', 'azure'],
              body: `Scheduled drift check detected out-of-band changes:\n\n\`\`\`hcl\n${diff}\n\`\`\``
            });
```

> [!WARNING]
> Grant the scheduled drift-check identity `Reader` + `Storage Blob Data Reader` (read-only on the state container) and pass `-lock=false` so a read-only audit job can never mutate Azure resources or block a production apply lock.

## Acceptance Drills

- Attempt to deploy a test resource in an unapproved Azure region and verify Azure Policy denies the deployment at the ARM control plane before state mutation.
- Run two concurrent `tofu apply` jobs against `03-aks-spoke-prod` and verify Azure Blob lease locking rejects the second writer with a `409 Conflict` lock error.
- Modify an NSG rule or tag manually in the Azure Portal, trigger `drift-check.yml`, and verify the workflow detects exit code `2` and creates a `[AZURE DRIFT]` issue with the exact attribute diff.
