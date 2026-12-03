---
title: Providers, Resources, and Data Sources in Depth
---

# Providers, Resources, and Data Sources in Depth

OpenTofu core is a graph engine and state manager; it has no built-in knowledge of AWS, Kubernetes, Azure, or DNS. Every infrastructure capability enters through **providers**—standalone binaries communicating with OpenTofu over a local gRPC protocol—which expose **resources** (managed lifecycle objects), **data sources** (read-only queries), **ephemeral resources** (transient runtime values), and **provider-defined functions**.

## Provider Architecture and Version Locking

When `tofu init` runs, OpenTofu resolves provider sources from `registry.opentofu.org` (unless overridden by an explicit hostname or mirror), downloads the platform-specific binary, and records cryptographic checksums in `.terraform.lock.hcl`.

```hcl
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.90"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      ManagedBy = "OpenTofu"
      Env       = var.environment
    }
  }
}
```

### Multi-Platform Dependency Lock Files

By default, `tofu init` only records `h1:` hashes for the host OS and architecture where `init` ran. If an engineer initializes a project on `darwin_arm64` and commits `.terraform.lock.hcl`, a Linux CI runner (`linux_amd64`) will fail `tofu init -lockfile=readonly` because its platform hash is missing.

Pre-populate hashes for every execution architecture before committing the lock file:

```bash
tofu providers lock \
  -platform=linux_amd64 \
  -platform=linux_arm64 \
  -platform=darwin_arm64
```

Commit `.terraform.lock.hcl` to version control and run `tofu init -lockfile=readonly` in CI so pipelines fail immediately if a provider binary changes unexpectedly.

> [!IMPORTANT]
> Never delete `.terraform.lock.hcl` to resolve a version conflict. Update the constraint in `required_providers` and run `tofu init -upgrade` so OpenTofu audits and re-locks the exact transitive change.

### Multiple Provider Configurations and Aliases

Targeting multiple regions, accounts, or clusters requires named `alias` configurations (or provider `for_each` instances, covered in [Provider Instances and `enabled`](../04-composition/09a-provider-instances-and-enabled.md)):

```hcl
provider "aws" {
  alias  = "us_west"
  region = "us-west-2"
}

resource "aws_s3_bucket" "dr_replica" {
  provider = aws.us_west
  bucket   = "${var.prefix}-dr-replica"
}
```

When passing an aliased provider into a child module, declare `configuration_aliases` in the child module's `required_providers` block and map them explicitly in the `module` call's `providers` map.

## Resources and the CRUD Lifecycle

A `resource` block declares a desired object that OpenTofu owns end-to-end. During `tofu plan` and `tofu apply`, OpenTofu invokes the provider's gRPC methods in a strict sequence:

1. **Read (Refresh)**: Fetches current remote state using the ID stored in OpenTofu state and reconciles out-of-band drift.
2. **PlanResourceChange**: Compares prior state, configuration, and proposed state to determine whether the change is a **no-op**, **in-place update**, or **replace** (`ForceNew`).
3. **ApplyResourceChange**: Executes `Create`, `Update`, or `Delete` against the remote API and returns the updated state object.

### In-Place Updates vs Replacement

Providers mark immutable attributes (such as `availability_zone` on an EBS volume or `vpc_id` on a subnet) as requiring replacement. When an immutable attribute changes, OpenTofu schedules a destroy-and-recreate (`-/+`), or create-then-destroy (`+/-`) when `lifecycle { create_before_destroy = true }` is set:

```hcl
resource "aws_launch_template" "app" {
  name_prefix   = "app-"
  image_id      = var.ami_id
  instance_type = var.instance_type

  lifecycle {
    create_before_destroy = true
  }
}
```

Use `name_prefix` instead of a static `name` whenever `create_before_destroy = true` is enabled; otherwise, the new resource collides with the existing resource name before deletion runs.

### Resource Timeouts

Long-running operations such as RDS cluster creation or EKS node group provisioning can exceed default provider timeouts. Override them per resource with `timeouts`:

```hcl
resource "aws_rds_cluster" "main" {
  cluster_identifier = "main-db"
  engine             = "aurora-postgresql"

  timeouts {
    create = "90m"
    update = "60m"
    delete = "60m"
  }
}
```

### Ephemeral Resources vs Managed Resources

Standard `resource` and `data` blocks persist their attributes in the state file. Since OpenTofu 1.11, `ephemeral` blocks and write-only resource attributes allow short-lived credentials, tokens, and TLS handshakes to exist strictly in memory during execution without ever touching state or plan files. See [Ephemeral Values and Write-Only Attributes](../05-confidence/12a-ephemeral-values-and-write-only-attributes.md) for full patterns.

## Data Sources and Evaluation Timing

A `data` block executes a read-only query against a provider. Unlike `resource` blocks, OpenTofu does not create, update, or delete the underlying object.

Evaluation timing depends entirely on whether the `data` source's arguments are known at plan time:

- **Known arguments**: OpenTofu reads the data source **during `tofu plan`**. Downstream resources receive concrete values immediately, producing an exact diff.
- **Unknown arguments or `depends_on`**: If any argument references a `(known after apply)` attribute—or if `depends_on` points to a resource with pending changes—OpenTofu **defers the read until `tofu apply`**.

```hcl
# Read during plan: arguments are static strings
data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
}

# Deferred until apply when aws_vpc.main does not yet exist
data "aws_subnets" "private" {
  filter {
    name   = "vpc-id"
    values = [aws_vpc.main.id]
  }
}
```

> [!CAUTION]
> Never add `depends_on` to a `data` source unless ordering strictly requires an unreferenced side effect (for example, an IAM policy attachment propagating before reading STS caller identity). Adding `depends_on` to a `data` source forces OpenTofu to defer its read to `apply` whenever the target changes, turning all downstream attributes into `(known after apply)`.

## Failure Modes and Diagnostics

### Provider Produced Inconsistent Result After Apply

This error occurs when the state returned by a provider's `ApplyResourceChange` RPC does not match the planned value—commonly caused by:

- **Eventual consistency**: A cloud API accepts a write and immediately returns stale or empty fields on the follow-up read.
- **Server-side normalization**: Passing `"10.0.0.0/16"` when the API canonicalizes or reorders JSON policies, tags, or CIDR lists.

Use canonicalized JSON (`jsonencode` with consistent key types, or `aws_iam_policy_document` data sources) and avoid trailing whitespace or unnormalized lists where providers preserve server-side ordering.

### Stale Data Source Assumptions in Long-Lived Plans

Because known `data` sources execute during `tofu plan` and their results are embedded in the saved plan file (`tofu plan -out=tfplan`), a plan saved hours before `tofu apply` acts on stale `data` values (such as an outdated AMI ID or rotated secret). Keep plan-to-apply windows short in CI/CD, and never commit saved plan files.

### Missing Provider Binary in Offline or Locked CI

If `tofu init` fails with `Failed to query available provider packages` or `checksum list has no entry for linux_amd64`, verify `.terraform.lock.hcl` includes all target platforms and check mirror configuration in [OCI Registries, Plugin Caching, and Air-Gapped Mirrors](08-oci-registries-and-airgapped-mirrors.md).
