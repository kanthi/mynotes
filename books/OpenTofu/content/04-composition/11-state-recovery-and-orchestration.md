---
title: State Recovery, Splitting, and Multi-Root Orchestration
---

# State Recovery, Splitting, and Multi-Root Orchestration

Monolithic OpenTofu state files become operational bottlenecks as infrastructure grows. Every `tofu plan` refreshes hundreds of unrelated resources, a single lock blocks multiple teams from shipping concurrently, and an accidental `destroy` or corrupted apply threatens the entire blast radius. Resolving these constraints requires three complementary capabilities: recovering safely from corrupted or out-of-sync state, splitting monolithic roots into isolated domain states without recreating live infrastructure, and coordinating dependencies across those roots with a deterministic directed acyclic graph (DAG) orchestrator.

![Splitting a monolithic OpenTofu state via backup and state mv into isolated network, database, and app roots coordinated by a DAG orchestrator.](../../images/diagram-opentofu-state-split-orchestration.svg)

## Anatomy of State Corruption and Drift

OpenTofu state (`terraform.tfstate`) is a versioned JSON document mapping configuration resource addresses to real-world provider IDs, attributes, schema versions, and dependency metadata. State diverges from reality through predictable failure modes:

- **Interrupted apply**: Network loss, OOM kills, or CI runner timeouts mid-apply leave resources provisioned in the cloud while the local or remote state update never completes.
- **Stale lock**: A crashed process leaves a lock record in the backend (such as an S3 DynamoDB lock item or S3 native `.tflock` object), blocking subsequent runs.
- **Concurrent manual edits**: Out-of-band console changes or competing automation mutate attributes without updating state, causing unexpected in-place updates or forced replacements.
- **Serial regression**: Restoring an outdated snapshot overwrites a higher `serial` number, causing OpenTofu to lose track of recently created resources.

> [!CAUTION]
> Never hand-edit `terraform.tfstate` directly in production. Even minor errors in `lineage`, `serial`, `schema_version`, or base64-encoded private provider metadata can silently corrupt resource tracking or trigger unintended destroys on the next plan.

## State Recovery Workflows

Before running any mutating state command, capture an immutable snapshot of the current remote state and verify its integrity.

### Snapshotting and Restoring State

Always pull and archive the raw JSON state before attempting recovery:

```bash
# 1. Capture a timestamped local backup of the remote state
tofu state pull > "backup-$(date -u +%Y%m%dT%H%M%SZ).tfstate"

# 2. Inspect serial, lineage, and tracked resource count
jq '{version, terraform_version, serial, lineage, resources: (.resources | length)}' backup-*.tfstate

# 3. Verify lock status before forcing an unlock (only after confirming no CI job is running)
tofu force-unlock -force "<LOCK_ID>"
```

If an apply wrote a broken state version and your backend supports object versioning (such as S3 with versioning enabled or GCS), restore the previous object version or push a verified backup with an incremented `serial`:

```bash
# Push a verified backup only when the target serial is strictly higher than the remote serial
tofu state push -force backup-20260315T101500Z.tfstate
```

### Reconciling Orphaned and Replaced Resources

When an apply fails after creating a cloud resource but before recording it in state, use `import` blocks (preferred for declarative auditability) or `tofu import` rather than deleting and recreating the resource. See [Provisioners and Import](10-provisioners-and-import.md) for declarative `import` block patterns.

When a resource was deleted out-of-band and should no longer be managed, remove it from state using a `removed` block so the operation is peer-reviewed in version control:

```hcl
removed {
  from = aws_instance.legacy_bastion

  lifecycle {
    destroy = false
  }
}
```

For emergency CLI intervention without a code commit, `tofu state rm` detaches the resource from state without calling the provider's delete API:

```bash
tofu state rm 'module.compute.aws_instance.legacy_bastion'
```

## Splitting a Monolithic State Safely

When a single root grows beyond ~150–300 resources or spans teams with different deployment cadences (for example, foundational VPC networking, stateful databases, and stateless application workloads), split it into independent root modules. The migration must preserve live infrastructure with zero downtime and zero resource recreation.

### Step 1: Design Target Root Boundaries

Group resources by **blast radius**, **rate of change**, and **ownership**:

1. **Network root (`01-network`)**: VPCs, subnets, NAT gateways, transit gateways, DNS zones. Changes rarely; high blast radius.
2. **Data root (`02-data`)**: RDS/Aurora clusters, Redis, S3 buckets, KMS keys. Changes infrequently; stateful.
3. **App root (`03-app`)**: ECS/EKS services, load balancers, IAM roles, autoscaling policies. Changes daily; low blast radius.

### Step 2: Freeze Writes and Snapshot the Monolith

Lock the monolithic root in CI/CD so no concurrent applies occur during the split, then pull a clean state backup:

```bash
cd infra/monolith
tofu init
tofu plan -detailed-exitcode   # Must exit 0 (no pending drift) before splitting
tofu state pull > ../monolith-pre-split.tfstate
cp ../monolith-pre-split.tfstate ../working-split.tfstate
```

### Step 3: Move Resources Across State Files

Initialize the target roots with their own isolated backend keys (configured as covered in [State and Backends](../03-providers-and-state/07-state-and-backends.md)), then pull empty or existing target states locally and transfer resources with `tofu state mv -state=... -state-out=...`:

```bash
# Initialize target network root and pull its initial state
cd ../01-network
tofu init
tofu state pull > ../network.tfstate

# Move VPC and subnet resources out of the monolith working state into network.tfstate
tofu state mv \
  -state=../working-split.tfstate \
  -state-out=../network.tfstate \
  'module.vpc' 'module.vpc'

tofu state mv \
  -state=../working-split.tfstate \
  -state-out=../network.tfstate \
  'aws_route53_zone.internal' 'aws_route53_zone.internal'
```

Repeat the same pattern for `02-data` and `03-app`. Using `-state` and `-state-out` against local copies lets you dry-run and inspect the exact JSON diff before touching remote backends.

### Step 4: Push Split States and Verify Zero-Diff Plans

Push each resulting state file to its new remote backend, update the HCL in each root to export outputs and consume upstream data, and verify that `tofu plan` reports zero changes in every root:

```bash
cd ../01-network
tofu state push ../network.tfstate
tofu plan -detailed-exitcode   # Expect exit code 0: No changes
```

> [!WARNING]
> If `tofu plan` proposes destroying or recreating any moved resource, stop immediately. The most common causes are mismatched resource addresses, missing `moved` blocks inside submodules, or implicit provider configuration differences (such as `default_tags` or region aliases) between the monolith and the new root.

### Step 5: Wire Cross-Root Data Exchange

Replace direct in-memory module attribute references (`module.vpc.private_subnet_ids`) with explicit cross-root contracts. Two production patterns exist:

1. **Read-only `terraform_remote_state` data source**: Simple and native, but couples consumers to the exact output schema and requires read permissions on the upstream state bucket.
2. **Published parameter store / SSM / Consul / Vault outputs**: Decouples state backends entirely; the upstream root writes `aws_ssm_parameter` values and downstream roots read `data.aws_ssm_parameter`.

```hcl
# In 03-app/data.tf (using terraform_remote_state with least-privilege IAM)
data "terraform_remote_state" "network" {
  backend = "s3"
  config = {
    bucket = "org-tofu-state-prod"
    key    = "prod/01-network/terraform.tfstate"
    region = "us-east-1"
  }
}

module "app" {
  source     = "../../modules/ecs-service"
  vpc_id     = data.terraform_remote_state.network.outputs.vpc_id
  subnet_ids = data.terraform_remote_state.network.outputs.private_subnet_ids
}
```

## Multi-Root Orchestration

Once infrastructure is split across dozens of roots and environments (`dev`, `staging`, `prod`), running `tofu apply` manually in the right order breaks down. Multi-root orchestrators construct a dependency DAG across roots, pass outputs as inputs, and execute independent branches in parallel.

### Terragrunt Stacks and `run-all`

Terragrunt remains a widely adopted OpenTofu-native orchestrator. Each live root defines a `terragrunt.hcl` file declaring `dependency` blocks and `include`d backend/provider boilerplate:

```hcl
# live/prod/03-app/terragrunt.hcl
include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules/ecs-service"
}

dependency "network" {
  config_path = "../01-network"

  mock_outputs = {
    vpc_id             = "vpc-00000000"
    private_subnet_ids = ["subnet-00000001", "subnet-00000002"]
  }
  mock_outputs_allowed_terraform_commands = ["validate", "plan"]
}

dependency "data" {
  config_path = "../02-data"

  mock_outputs = {
    db_endpoint = "mock-db.internal:5432"
  }
  mock_outputs_allowed_terraform_commands = ["validate", "plan"]
}

inputs = {
  vpc_id      = dependency.network.outputs.vpc_id
  subnet_ids  = dependency.network.outputs.private_subnet_ids
  db_endpoint = dependency.data.outputs.db_endpoint
}
```

Terragrunt resolves the DAG and runs `network` before `data` and `app`, while executing independent roots (such as multiple microservices in `03-app`) concurrently:

```bash
# Plan the entire environment DAG with bounded parallelism
terragrunt run-all plan --terragrunt-parallelism 4

# Apply only changed roots and their downstream dependents
terragrunt run-all apply --terragrunt-non-interactive
```

### Alternative Orchestration Models

| Orchestrator | Execution Model | Best Fit | Key Trade-Off |
| :--- | :--- | :--- | :--- |
| **Terragrunt** | CLI wrapper generating backend/provider configs + DAG `run-all` | Teams wanting DRY configs and local + CI parity | Adds a wrapper layer and HCL-like DSL on top of OpenTofu |
| **OpenTofu + CI DAG (GitHub Actions / GitLab / Dagger)** | Native `tofu` per root; CI workflow matrix/needs defines order | Teams preferring pure OpenTofu without wrapper tools | Cross-root outputs must go through remote state or SSM |
| **GitOps Platforms (Spacelift / Atlantis / Scalr / Env0)** | Server-side PR plan/apply with dependency triggers (`depends_on` stacks) | Organizations needing RBAC, policy gates, and drift schedules | External platform dependency or self-hosted control plane |

## Production Failure Modes and Mitigations

- **Circular root dependencies**: Splitting resources poorly (for example, security groups in `01-network` referencing app IAM roles in `03-app`) creates a cycle that blocks DAG execution. Break cycles by placing shared IAM/security group shells in the lower layer or passing ARNs via predictable naming conventions.
- **Unapplied upstream changes during `run-all plan`**: When `01-network` has pending changes that create new outputs, `03-app` fails to plan unless `mock_outputs` are configured for `plan` and `validate`, or the CI pipeline applies upstream roots before planning downstream ones.
- **Partial `run-all apply` failure**: If `02-data` fails mid-DAG, downstream `03-app` is skipped while sibling branches may still succeed. Always pair DAG orchestration with idempotent roots, `prevent_destroy = true` on stateful resources (see [Workspaces, Lifecycle, and Dependencies](09-workspaces-lifecycle-dependencies.md)), and automated drift detection.
