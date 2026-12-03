---
unnumbered: true
---

# OpenTofu

OpenTofu is an open-source, declarative infrastructure-as-code (IaC) engine stewarded by the Linux Foundation and the Cloud Native Computing Foundation (CNCF). It compiles HashiCorp Configuration Language (HCL) declarations into a directed acyclic graph (DAG) of resource dependencies, compares the desired topology against a persisted state snapshot and live remote APIs, and executes the minimal set of create, update, and destroy operations through out-of-process gRPC provider plugins.

Unlike imperative provisioning scripts that fail halfway and leave orphaned resources without a recovery path, OpenTofu separates **graph planning** from **execution**. Every change produces a deterministic, inspectable execution plan before any mutating API call leaves the workstation or CI runner.

> [!IMPORTANT]
> This book targets OpenTofu **1.8 through 1.10+** production workflows, covering client-side state encryption, early variable/local evaluation in `backend` and `module` blocks, `ephemeral` values with write-only attributes, `provider` `for_each` instances, `removed` lifecycle blocks, `tofu test` mocking, and OCI registry mirrors.

## Execution Architecture and Core Contract

Every OpenTofu run reconciles three sources of truth:

1. **Configuration (`.tf` / `.tofu`)**: The desired resource graph declared in HCL.
2. **State (`terraform.tfstate`)**: The last-known mapping between HCL resource addresses and remote provider IDs, optionally encrypted client-side with AES-GCM via KMS, PBKDF2, or OpenBao/Vault keys.
3. **Remote APIs**: Live infrastructure queried during the refresh phase via provider `ReadResource` RPCs.

```text
  [.tf / .tofu config] ──┐
                         ├──► [DAG Builder & Evaluator] ──► [tofu plan] ──► Binary Plan File
  [Encrypted State]  ────┤                                                        │
                         │                                                        ▼
  [Live Cloud APIs]  ────┘                                                  [tofu apply]
       ▲                                                                          │
       └──────────────────────── gRPC Provider Plugins ◄──────────────────────────┘
```

### Minimal Runnable Verification

The following self-contained example uses the built-in `terraform_data` resource and `check` assertion blocks so it runs locally with zero cloud credentials or external provider downloads:

```hcl
# main.tf
terraform {
  required_version = ">= 1.8.0"
}

variable "environment" {
  type    = string
  default = "staging"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging, or prod."
  }
}

locals {
  service_tag = "app-${var.environment}-v1"
}

resource "terraform_data" "service_manifest" {
  input = {
    tag       = local.service_tag
    immutable = var.environment == "prod"
  }
}

check "production_immutability" {
  assert {
    condition     = var.environment != "prod" || terraform_data.service_manifest.output.immutable
    error_message = "Production manifests must enforce immutability."
  }
}

output "manifest" {
  value = terraform_data.service_manifest.output
}
```

Execute the standard init-plan-apply cycle from the directory containing `main.tf`:

```bash
tofu init
tofu plan -var="environment=prod" -out=tfplan
tofu apply tfplan
tofu output -json manifest
```

### Primary Failure Modes

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **State Lock Contention** | Concurrent CI pipelines or crashed runs leave a backend lock active | Use backend locking (S3/DynamoDB or S3 native lockfiles, PostgreSQL, GCS) and never pass `-lock=false` in automation |
| **Partial Apply Drift** | API rate limits, IAM denials, or timeouts abort `apply` mid-graph | Re-run `tofu plan` to reconcile partial state; isolate blast radius into smaller state boundaries |
| **Unencrypted Secret Leakage** | Sensitive attributes stored in plaintext inside `terraform.tfstate` | Enable OpenTofu client-side `encryption {}` blocks and use `ephemeral` resources with write-only attributes |
| **Provider ABI/Checksum Drift** | Unpinned providers pull breaking minor releases across runners | Commit `.terraform.lock.hcl` to version control and run `tofu init -locked=true` in CI |

> [!WARNING]
> Never edit `terraform.tfstate` by hand or delete state files to resolve drift. Use `moved`, `removed`, and `import` blocks in HCL so state transitions remain peer-reviewed and reproducible.

## Book Structure and Chapter Map

The chapters progress from DAG execution internals and HCL type safety to multi-region composition, automated testing, and enterprise platform engineering.

### Part 1: First Principles and Runtime Internals

Establishes why OpenTofu exists, how the core binary orchestrates gRPC provider plugins and DAG walks, and how to structure repositories for scale.

- [The OpenTofu Story](content/01-first-principles/01-the-opentofu-story.md): Governance under the CNCF/Linux Foundation, license lineage, and ecosystem compatibility guarantees.
- [Architecture and Core Concepts](content/01-first-principles/02-architecture-and-core-concepts.md): Graph construction, `PlanResourceChange` vs `ApplyResourceChange`, state serialization, and lock semantics.
- [Installation and Project Structure](content/01-first-principles/03-installation-and-project-structure.md): Binary verification, `.tofu` vs `.tf` file precedence, directory layouts, and `.terraform.lock.hcl` hygiene.

### Part 2: The HCL Language and Type System

Covers expression evaluation, strict type constraints, and compile-time/runtime validation primitives.

- [HCL Syntax](content/02-language/04-hcl-syntax.md): Blocks, arguments, expressions, `for` comprehensions, splat operators, and heredocs.
- [Variables, Locals, and Outputs](content/02-language/05-variables-locals-outputs.md): Input precedence, variable `validation` blocks, `sensitive` propagation, and `precondition`/`postcondition` contracts.
- [Convert and Assume Functions](content/02-language/05a-convert-and-assume-functions.md): Explicit type coercion with `try`, `can`, and type-safe conversion patterns.
- [Type System, Dynamic, and Check Blocks](content/02-language/05b-type-system-dynamic-and-check-blocks.md): Structural `object` and `optional()` attributes, `dynamic` block expansion, and continuous `check` assertions.

### Part 3: Providers, State, and Distribution

Explains provider lifecycle, remote state backends, client-side encryption, and air-gapped artifact distribution.

- [Providers, Resources, and Data Sources](content/03-providers-and-state/06-providers-resources-data-sources.md): Provider protocol v5/v6, plugin discovery, data source read timing, and dependency edges.
- [State and Backends](content/03-providers-and-state/07-state-and-backends.md): Remote backend configuration, locking protocols, early evaluation in backend blocks, and client-side state encryption.
- [OCI Registries and Air-Gapped Mirrors](content/03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md): Distributing modules and provider mirrors as OCI artifacts, `provider_installation` overrides, and offline verification.

### Part 4: Composition, Refactoring, and Recovery

Addresses multi-component architecture, zero-downtime state refactoring, and disaster recovery from corrupted or out-of-band state.

- [Modules](content/04-composition/08-modules.md): Interface design, semantic versioning, `source` early evaluation, and dependency inversion.
- [Refactoring with Moved and Removed](content/04-composition/08a-refactoring-moved-removed.md): Safe resource renames, module extractions, and `removed` blocks with `destroy = false`.
- [Workspaces, Lifecycle, and Dependencies](content/04-composition/09-workspaces-lifecycle-dependencies.md): `create_before_destroy`, `prevent_destroy`, `ignore_changes`, `replace_triggered_by`, and workspace isolation limits.
- [Provider Instances and Enabled](content/04-composition/09a-provider-instances-and-enabled.md): Multi-region and multi-account topologies using `for_each` on `provider` blocks and conditional resource instantiation.
- [Provisioners and Import](content/04-composition/10-provisioners-and-import.md): Declarative `import` blocks, `tofu plan -generate-config-out`, and why provisioners remain a last resort.
- [State Recovery and Orchestration](content/04-composition/11-state-recovery-and-orchestration.md): Recovering from split-brain state, targeted `apply`, `tofu state` surgery, and multi-stack orchestration.

### Part 5: Confidence, Testing, and Secrets Hygiene

Focuses on shift-left verification, mocking without cloud spend, and eliminating plaintext secrets from state and plan artifacts.

- [Testing, Validation, and Policy](content/05-confidence/11-testing-validation-policy.md): Native `tofu test` suites, `run` blocks, static analysis, and OPA/Rego policy gates on plan JSON.
- [Mocks and Overrides in Tofu Test](content/05-confidence/11b-mocks-and-overrides-in-tofu-test.md): `mock_provider`, `override_resource`, `override_data`, and deterministic unit testing of complex modules.
- [Security and Secrets](content/05-confidence/12-security-and-secrets.md): Threat modeling state files, client-side encryption key rotation, OIDC workload identity, and least-privilege IAM.
- [Ephemeral Values and Write-Only Attributes](content/05-confidence/12a-ephemeral-values-and-write-only-attributes.md): Keeping short-lived tokens, passwords, and TLS keys out of state and plan files using `ephemeral` blocks and write-only resource arguments.

### Part 6: Enterprise Engineering and Production Capstones

Synthesizes all concepts into CI/CD automation, custom Go provider development, and four end-to-end production systems.

- [CI/CD and GitOps](content/06-enterprise/13-cicd-gitops.md): Plan-on-PR workflows, OIDC authentication, artifact signing, concurrency queues, and Atlantis/Digger/Spacelift patterns.
- [Enterprise Patterns](content/06-enterprise/14-enterprise-patterns.md): Blast-radius partitioning, landing zones, internal module registries, and cost/drift governance.
- [Custom Providers in Go](content/06-enterprise/14b-custom-providers-in-go.md): Building production providers with `terraform-plugin-framework`, schema design, CRUD reconciliation, and acceptance tests.
- [Project: EKS Karpenter Migration and BYOC Portal](content/06-enterprise/16-project-eks-karpenter-migration-and-byoc-portal.md): Zero-downtime Kubernetes compute migration and multi-tenant Bring-Your-Own-Cloud provisioning.
- [Project: Drift Detection and Policy-as-Code](content/06-enterprise/17-project-drift-detection-and-policy-as-code.md): Scheduled non-mutating drift sweeps, Slack/PagerDuty alerting, and automated Conftest/OPA enforcement.
- [Project: Chaos DR GameDay Harness](content/06-enterprise/18-project-chaos-dr-gameday-harness.md): Reproducible regional failover drills, state backup restoration, and RTO/RPO verification.
- [Project: Azure Landing Zone and Drift Pipeline](content/06-enterprise/19-project-azure-landing-zone-and-drift-pipeline.md): Management group hierarchies, hub-spoke networking, and continuous compliance reconciliation on Azure.
- [Conclusion](content/06-enterprise/15-conclusion.md): Production readiness checklist and architectural trade-off summary.
