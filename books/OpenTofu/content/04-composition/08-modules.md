---
title: 'Modules: Building Reusable Infrastructure Components'
---

# Modules: Building Reusable Infrastructure Components

An OpenTofu module is any directory containing `.tf` or `.tofu` configuration files. Every OpenTofu execution starts in a single **root module**—the working directory where `tofu init`, `tofu plan`, and `tofu apply` run—and branches outward into **child modules** via `module` blocks. Modules encapsulate resource graphs behind explicit input variables and output values, turning raw provider primitives into versioned, testable infrastructure components.

![OpenTofu root module and child module composition showing the root owning backend and providers while passing explicit inputs and wiring outputs between network, database, and service child modules.](../../images/diagram-opentofu-module-tree.svg)

## Root vs. Child Module Responsibilities

OpenTofu enforces a strict asymmetry between the root module and child modules. Confusing these roles is the single most common source of brittle, unmaintainable module trees.

| Concern | Root Module | Child Module |
| --- | --- | --- |
| `terraform` / `backend` block | Owns backend configuration and state encryption | Never defines `backend` or `encryption` |
| `provider` blocks | Configures credentials, regions, default tags, and aliases | Declares `required_providers` (`configuration_aliases` if needed), never `provider` blocks |
| `variable` blocks | Environment-specific configuration (often via `.tfvars`) | Public API contract with explicit `type`, `validation`, and `description` |
| `output` blocks | Exposes endpoints/IDs for humans, CI, or downstream stacks | Exposes attributes needed by sibling modules or the root |
| State blast radius | Owns one state file per root directory | Shares the calling root's state file |

> [!IMPORTANT]
> Never place `provider` blocks inside a child module. A child module that configures its own `provider` block cannot be used with `count`, `for_each`, or `lifecycle { enabled = ... }`, and removing that `module` block later causes OpenTofu to fail with `Provider configuration not present` during destroy because the provider configuration disappeared alongside the resources.

## Designing Module Interfaces and Boundaries

A well-bounded module models a cohesive operational lifecycle rather than an arbitrary resource grouping. Put resources together when they change together, share a failure domain, and require the same permissions. Separate them when they have different change frequencies (for example, a VPC and its subnets versus an application service deployed ten times a day).

### Explicit Inputs, Types, and Contracts

Use strongly typed object inputs with `optional()` attributes and `validation` blocks instead of dozens of flat primitive variables or untyped `any` maps. Grouping related settings into a typed object keeps the module signature stable as options grow:

```hcl
# modules/postgres_cluster/variables.tf
variable "name" {
  type        = string
  description = "Cluster identifier used for naming and tagging."

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.name))
    error_message = "name must be 3-31 lowercase alphanumeric characters or hyphens, starting with a letter."
  }
}

variable "network" {
  type = object({
    vpc_id             = string
    subnet_ids         = list(string)
    allowed_cidr_blocks = optional(list(string), [])
  })
  description = "VPC placement and ingress rules for the database."

  validation {
    condition     = length(var.network.subnet_ids) >= 2
    error_message = "At least two subnets across distinct availability zones are required."
  }
}

variable "engine" {
  type = object({
    version               = optional(string, "16.4")
    instance_class        = optional(string, "db.t4g.medium")
    allocated_storage_gib = optional(number, 50)
    multi_az              = optional(bool, true)
  })
  default     = {}
  description = "Database engine and sizing parameters."
}
```

### Outputs as Composition Wiring

Child modules cannot read each other's internal resources directly. The root module wires them together by passing outputs from one child module into the inputs of another, which automatically establishes dependency edges in the OpenTofu graph:

```hcl
# environments/prod/main.tf
module "network" {
  source = "../../modules/network"

  name       = "prod-core"
  cidr_block = "10.20.0.0/16"
  az_count   = 3
}

module "database" {
  source = "../../modules/postgres_cluster"

  name = "orders-db"
  network = {
    vpc_id              = module.network.vpc_id
    subnet_ids          = module.network.private_subnet_ids
    allowed_cidr_blocks = [module.network.app_subnet_cidr]
  }
}
```

> [!TIP]
> Return structured, minimal outputs rather than dumping entire resource objects (`output "vpc" { value = aws_vpc.this }`). Exporting an entire resource couples callers to provider schema details and makes internal refactoring painful without breaking downstream consumers.

## Module Sources, Pinning, and Early Evaluation

The `source` argument in a `module` block tells `tofu init` where to fetch the module's files. Production configurations must pin external modules to immutable revisions so `tofu init -upgrade` or a fresh CI runner never pulls unreviewed changes.

### Supported Source Types

| Source Type | Example `source` Value | Pinning Mechanism |
| --- | --- | --- |
| Local path | `../../modules/network` | Same Git commit as the root module |
| OpenTofu / Terraform Registry | `registry.opentofu.org/terraform-aws-modules/vpc/aws` | `version = "~> 5.16.0"` |
| OCI Registry (OpenTofu 1.10+) | `oci://ghcr.io/acme/modules/vpc` | `version = "1.4.2"` or digest |
| Git over HTTPS / SSH | `git::https://github.com/acme/tf-modules.git//modules/vpc?ref=a1b2c3d4e5f6` | Full 40-char commit SHA (tags are mutable) |
| Object storage | `s3::https://s3.us-east-1.amazonaws.com/acme-tf-modules/vpc-1.4.2.zip` | Versioned artifact key |

OpenTofu 1.10 added native `oci://` module sources alongside [OCI registries and air-gapped mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md), allowing teams to distribute, sign (via Cosign/Sigstore), and cache modules in the same container registries already used for application images.

### Early Variable Evaluation in `source` and `version`

Since OpenTofu 1.8, `module` `source` and `version` arguments support limited early evaluation of `var` and `local` values (provided those values do not depend on resources, data sources, or module outputs). This is useful when promoting a pinned module version across environments via `.tfvars` or CI inputs:

```hcl
variable "network_module_version" {
  type    = string
  default = "2.3.1"
}

module "network" {
  source  = "oci://ghcr.io/acme/tofu-modules/network"
  version = var.network_module_version

  name = "staging-core"
}
```

> [!WARNING]
> Avoid making `source` itself dynamic across unrelated module implementations (for example switching between a local stub and a remote registry path via a variable). Changing `source` swaps the underlying resource addresses or schemas on disk and forces `tofu init` to re-download modules whenever inputs change.

## Passing Providers: Default, Explicit, and Dynamic

By default, a child module inherits the caller's unaliased (default) provider configuration for each provider in its `required_providers` block. When a child module needs multiple configurations of the same provider—such as a primary region and a disaster-recovery replica region, or a hub account and a spoke account—it declares `configuration_aliases` in its `required_providers` block:

```hcl
# modules/replicated_bucket/versions.tf
terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source                = "hashicorp/aws"
      version               = "~> 5.80"
      configuration_aliases = [aws.primary, aws.replica]
    }
  }
}
```

The root module then maps its own provider configurations (including `for_each` provider instances introduced in OpenTofu 1.9, covered in [Provider Instances with for_each and the enabled Meta-Argument](09a-provider-instances-and-enabled.md)) into the child module's `providers` map:

```hcl
module "audit_logs" {
  source = "../../modules/replicated_bucket"

  providers = {
    aws.primary = aws.by_region["us-east-1"]
    aws.replica = aws.by_region["eu-west-1"]
  }

  bucket_prefix = "acme-audit"
}
```

## Scaling Modules with `count`, `for_each`, and `lifecycle.enabled`

Modules support the same instance meta-arguments as resources:

- **`for_each`**: Preferred whenever deploying multiple named instances (for example, one `module "service"` per microservice in a map). Keyed instances remain stable in state when items are added or removed from the map.
- **`count`**: Appropriate only for identical, interchangeable instances indexed by position. Removing an element from the middle of a list shifts every subsequent index and triggers unnecessary destroy-and-recreate churn.
- **`lifecycle { enabled = <bool> }`** (OpenTofu 1.11+): Replaces the `count = var.enable_foo ? 1 : 0` pattern for toggling an entire module on or off without forcing `[0]` indexing on every module output reference.

```hcl
locals {
  services = {
    checkout = { port = 8080, replicas = 3 }
    catalog  = { port = 8081, replicas = 2 }
  }
}

module "ecs_service" {
  for_each = local.services
  source   = "../../modules/ecs_service"

  name     = each.key
  port     = each.value.port
  replicas = each.value.replicas
  vpc_id   = module.network.vpc_id
}

module "bastion" {
  source = "../../modules/bastion"

  lifecycle {
    enabled = var.enable_bastion
  }

  vpc_id    = module.network.vpc_id
  subnet_id = module.network.public_subnet_ids[0]
}
```

## Module Composition Patterns and Failure Modes

### Keep Module Trees Shallow

A practical upper bound is two to three levels: `root -> service_stack -> primitive_module` (or just `root -> component_module`). Deeply nested wrapper chains (`root -> platform -> app -> compute -> ec2`) obscure which variables actually reach which resources, multiply boilerplate pass-through variables, and make `moved` refactoring across boundaries error-prone.

Prefer **flat composition** in the root module: instantiate `module "network"`, `module "iam"`, and `module "compute"` side by side and pass outputs between them, rather than having `compute` instantiate `network` internally.

### Continuous Verification Inside Modules

Modules can embed `check` blocks (with optional scoped `data` sources) and `precondition`/`postcondition` blocks to validate invariants at runtime without halting `apply` on non-critical drift:

```hcl
check "private_subnets_have_nat" {
  data "aws_route_table" "private" {
    for_each  = toset(var.private_subnet_ids)
    subnet_id = each.value
  }

  assert {
    condition = alltrue([
      for rt in data.aws_route_table.private :
      anytrue([for r in rt.routes : r.nat_gateway_id != ""])
    ])
    error_message = "Every private subnet passed to this module must route default traffic to a NAT gateway."
  }
}
```

### Common Failure Modes

1. **Provider blocks inside child modules**: Blocks `for_each`/`count` on the module and strands resources in state if the module block is ever removed. Always pass providers from the root via `providers = { ... }`.
2. **Oversized "god modules"**: Putting VPC, EKS cluster, RDS, and application deployments into a single root/module creates slow plans, high state lock contention, and large blast radii. Split along ownership and change-rate boundaries.
3. **Unpinned Git branches (`?ref=main`)**: Causes non-deterministic builds where identical root code produces different plans on Tuesday than on Monday. Pin to immutable commit SHAs or registry semantic versions.
4. **Leaky `depends_on` on modules**: Putting `depends_on = [module.network]` on a downstream module forces OpenTofu to treat *every* resource in `module.network` as an opaque dependency, often turning known attribute values into `(known after apply)` and cascading replacements. Wire explicit outputs (`vpc_id = module.network.vpc_id`) instead.
