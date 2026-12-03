---
title: Enterprise-Scale Patterns and Production Operations
---

# Enterprise-Scale Patterns and Production Operations

As an organization grows from a handful of engineers managing one VPC to dozens of product teams provisioning multi-region clusters, databases, and landing zones, monolithic OpenTofu configurations collapse under slow plan times, high blast radius, and state-lock contention. Scaling OpenTofu to enterprise workloads requires architectural boundaries around state, repeatable module distribution, multi-account orchestration, end-to-end state encryption, and automated compliance gates.

## Blast-Radius Isolation and State Decomposition

A single root module containing VPCs, IAM roles, Kubernetes clusters, RDS databases, and DNS records forces every small DNS change to refresh hundreds of unrelated API resources and locks out the entire platform team during applies.

### Layering by Rate of Change and Ownership

Decompose infrastructure into independent state files ordered by **change frequency** and **failure impact**:

```text
envs/prod/
├── 00-foundation/        # AWS Organizations, SCPs, KMS root keys, OIDC providers (changes: quarterly)
├── 10-network/           # VPC, Transit Gateway, subnets, NAT, Route53 zones (changes: monthly)
├── 20-data/              # RDS Aurora, ElastiCache, S3 buckets (changes: weekly)
├── 30-compute-platform/  # EKS cluster, Karpenter, ingress controllers (changes: weekly)
└── 40-app-edge/          # CloudFront, WAF, app-specific IAM roles, SQS (changes: daily)
```

Each layer exposes only the minimal contract needed by downstream layers—either via `terraform_remote_state` (read-only S3/GCS state access) or, preferably, via **SSM Parameter Store / Cloud Parameter** lookups so downstream layers have zero IAM access to upstream state files (which may contain sensitive attributes).

```hcl
# In 10-network/outputs.tf — publish non-sensitive IDs to SSM
resource "aws_ssm_parameter" "private_subnet_ids" {
  name  = "/platform/prod/network/private_subnet_ids"
  type  = "StringList"
  value = join(",", aws_subnet.private[*].id)
}

# In 30-compute-platform/data.tf — consume without reading network state
data "aws_ssm_parameter" "private_subnet_ids" {
  name = "/platform/prod/network/private_subnet_ids"
}

locals {
  private_subnet_ids = split(",", data.aws_ssm_parameter.private_subnet_ids.value)
}
```

> [!TIP]
> Prefer parameter stores (AWS SSM Parameter Store, GCP Secret Manager/Config, Azure App Configuration) or dedicated read-only output endpoints over `terraform_remote_state`. `terraform_remote_state` grants read access to the entire upstream state JSON, coupling IAM permissions and exposing upstream attributes that were never meant to be shared.

### Avoiding Anti-Patterns: Workspaces for Environment Isolation

CLI workspaces (`tofu workspace select prod`) share the same backend configuration and IAM role by default. A single typo or forgotten `workspace select` can apply `dev` changes against `prod`, or grant `dev` developers read access to `prod` state in the same S3 bucket. For production isolation across `dev`, `staging`, and `prod`, use **separate directories (or separate state keys in separate cloud accounts)** with distinct OIDC IAM roles per environment. Reserve CLI workspaces strictly for ephemeral feature-branch previews inside a sandbox account.

## Repository Topologies: Monorepo vs. Polyrepo

| Dimension | Monorepo (`infra-live` + `modules/`) | Polyrepo (Per-Domain Repos + Versioned Module Repos) |
| :--- | :--- | :--- |
| **Refactoring** | Atomic PRs can update a module and all callers together | Requires publishing a module release, then opening PRs in N consumer repos |
| **Access Control** | Coarse (Git CODEOWNERS + CI directory checks) | Fine-grained GitHub/GitLab repo permissions per team |
| **CI Complexity** | Requires path filtering or orchestrators (Digger, Terramate) | Simple per-repo pipelines; triggers only on relevant commits |
| **Module Versioning** | Relative paths (`../../modules/vpc`) or pinned Git tags | Strict SemVer Git tags or OCI registry artifacts (`oci://...`) |

Most high-performing platform teams adopt a **hybrid model**:

- **Platform Modules** live in dedicated versioned repositories (or an internal OCI registry; see [OCI Registries and Air-Gapped Mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md)) released with SemVer tags (`v2.4.0`).
- **Live Environments** (`dev`, `staging`, `prod`) live in a structured monorepo organized by account/region/layer, orchestrated by Terramate or Digger so cross-layer dependencies are explicit.

## Multi-Account and Multi-Region Orchestration

Enterprise cloud estates isolate workloads across dozens or hundreds of AWS accounts, GCP projects, or Azure subscriptions. Hardcoding `provider "aws"` blocks for each account creates brittle copy-paste configurations.

### Dynamic Role Assumption with OpenTofu Provider Iteration

Since OpenTofu 1.9+, `for_each` is supported on `provider` blocks, enabling declarative multi-region or multi-account deployments without duplicating provider blocks (see [Provider Instances and Enabled](../04-composition/09a-provider-instances-and-enabled.md)).

```hcl
variable "target_regions" {
  type    = set(string)
  default = ["us-east-1", "eu-west-1", "ap-southeast-1"]
}

provider "aws" {
  alias  = "regional"
  region = each.value
  for_each = var.target_regions

  assume_role {
    role_arn     = "arn:aws:iam::${var.workload_account_id}:role/PlatformDeployRole"
    session_name = "tofu-regional-rollout"
  }
}

module "regional_guardrails" {
  for_each = var.target_regions
  source   = "oci://ghcr.io/acme-platform/tofu-modules/regional-guardrails?tag=1.3.0"

  providers = {
    aws = aws.regional[each.key]
  }
}
```

### Stack Orchestration with Terramate

When you must apply changes in topological order (`00-foundation` -> `10-network` -> `30-compute-platform`) across 40 accounts, raw `tofu` commands do not know about cross-state ordering. Terramate adds a DAG layer on top of standard OpenTofu root modules without wrapping state in proprietary formats:

```hcl
# envs/prod/30-compute-platform/stack.tm.hcl
stack {
  name        = "prod-compute-platform"
  description = "EKS and Karpenter platform layer"
  id          = "a8f4c12e-9b10-4c72-8f11-1d2e3f4a5b6c"

  after = [
    "../10-network",
    "../20-data",
  ]

  tags = ["prod", "eks"]
}
```

Running `terramate run --changed -- tofu plan -out=tfplan` detects only the stacks touched by the current Git diff (plus their transitive dependents if configured), orders them according to `after`, and runs native `tofu` inside each directory.

## End-to-End State and Plan Encryption

Standard S3 or GCS server-side encryption (SSE-KMS) encrypts state at rest in the cloud bucket, but anyone with `s3:GetObject`—or any backup snapshot—receives plaintext JSON containing database passwords, TLS private keys, and API tokens. OpenTofu's native `encryption` block encrypts both state files and saved plan files **client-side** before they ever leave the runner.

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "state_key" {
      kms_key_id = "arn:aws:kms:us-east-1:111122223333:key/8c2d1f4a-1234-4abc-9def-0123456789ab"
      region     = "us-east-1"
    }

    method "aes_gcm" "default" {
      keys = key_provider.aws_kms.state_key
    }

    state {
      method   = method.aes_gcm.default
      enforced = true
    }

    plan {
      method   = method.aes_gcm.default
      enforced = true
    }
  }
}
```

With `enforced = true`, OpenTofu refuses to read or write unencrypted state or plan files. Even if an attacker compromises the state bucket or exfiltrates a CI artifact, the payload is unreadable without `kms:Decrypt` permission on the KMS key.

> [!WARNING]
> During migration from unencrypted state to encrypted state, temporarily add a `fallback` block inside `state { ... }` pointing to `method.unencrypted.migration` (`enforced = false`), run `tofu apply` or `tofu refresh` once so OpenTofu re-writes the state encrypted, and then remove the `fallback` block and set `enforced = true`.

## Module Governance and Internal Registries

Unconstrained `source = "git::https://..."` references across teams lead to version sprawl, broken transitive dependencies, and supply-chain risk.

1. **Publish modules to an OCI registry**: OpenTofu natively pulls modules from OCI-compliant registries (`ghcr.io`, AWS ECR, Google Artifact Registry, Harbor) using `tofu init`. OCI artifacts support immutable digests, Cosign cryptographic signatures, and vulnerability scanning.
2. **Enforce SemVer pinning and deprecation**: Require `version` constraints (`~> 2.3.0`) or immutable OCI tags; block `main` or `latest` branch refs in CI via OPA.
3. **Provide golden modules with opinionated defaults**: A golden RDS module should default to `storage_encrypted = true`, `deletion_protection = true`, `backup_retention_period >= 14`, and `publicly_accessible = false`, exposing escape hatches only behind explicit, auditable boolean variables.

## FinOps, Guardrails, and Drift Operations

Production operations require continuous feedback loops after `tofu apply` succeeds:

- **Pre-merge cost estimation**: Tools like Infracost parse `tfplan.json` on every PR and post the monthly delta (`+$412/mo` for a NAT Gateway + `m6i.xlarge` nodes), flagging unexpected spend before merge.
- **Policy-as-Code (OPA/Conftest)**: Evaluate `tfplan.json` against Rego rules—for example, blocking `0.0.0.0/0` ingress on port 22, requiring `Owner` and `CostCenter` tags, or denying unapproved instance families.
- **Scheduled drift detection**: Run `tofu plan -detailed-exitcode -lock=false` on a cron schedule (every 4–12 hours). Exit code `2` indicates out-of-band console changes; alert the owning team via Slack/PagerDuty or open an automated reconciliation PR.

## Production Operations Failure Modes

### 1. State File Bloat and Refresh Latency

A single state file exceeding 1,500–2,000 resources causes `tofu plan` to hit cloud API rate limits (`ThrottlingException`) and take 15+ minutes per run.

- **Fix**: Split the state along service boundaries using `moved` and `removed` blocks (or `tofu state mv` between backends) so each root module manages at most 100–300 resources. For urgent hotfixes during an incident, use `-refresh=false` only when you are certain no out-of-band drift affects the target resource.

### 2. Circular Dependencies Across State Layers

Layer A (`network`) needs an ALB DNS name from Layer B (`compute`), while Layer B needs VPC subnet IDs from Layer A.

- **Fix**: Break the cycle at the architectural boundary. Either create the Route53 hosted zone in `network` and delegate record creation to `compute`, or introduce a thin `40-app-edge` layer that consumes outputs from both `network` and `compute` without either depending on the other.

### 3. KMS Key Deletion or Rotation Locking Out Encrypted State

If the KMS key used by `encryption.key_provider.aws_kms` is scheduled for deletion or its key policy revokes the CI role's `kms:Decrypt` permission, all `tofu` commands fail immediately.

- **Fix**: Protect state-encryption KMS keys with `deletion_window_in_days = 30`, `lifecycle { prevent_destroy = true }`, and an SCP denying `kms:ScheduleKeyDeletion` on keys tagged `Purpose = opentofu-state-encryption`. Always maintain an emergency break-glass IAM role in the KMS key policy.
