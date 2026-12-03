---
title: Provider Instances with for_each and the enabled Meta-Argument
---

# Provider Instances with for_each and the enabled Meta-Argument

Two long-standing HCL limitations forced teams into awkward workarounds: copy-pasting aliased `provider` blocks for every region or AWS account, and writing `count = var.create_x ? 1 : 0` with `[0]` indexing everywhere to toggle a single resource or module. OpenTofu 1.9 introduced `for_each` on `provider` blocks, and OpenTofu 1.11 introduced `lifecycle.enabled` to replace the `count` toggle idiom cleanly.

![Retiring a region in two applies: the provider iterates the superset, resources the subset.](../../images/diagram-provider-instance-superset.svg)

## Dynamic Provider Instances with `for_each` (OpenTofu 1.9+)

Before OpenTofu 1.9, deploying across five AWS regions or twenty Kubernetes clusters required writing five or twenty static `provider` blocks with hardcoded `alias` names—and duplicating every `module` call to match. OpenTofu 1.9 allows `for_each` directly inside an aliased `provider` block.

### Syntax and Rules

1. **An `alias` is mandatory**: Default (unaliased) providers cannot use `for_each`.
2. **Valid collection types**: `for_each` accepts a `map`, an `object`, or a `set(string)`.
3. **Static-enough keys**: Keys in the provider `for_each` cannot depend on resource attributes that are unknown at plan time; they must resolve from variables, locals, or early-evaluated expressions.

```hcl
variable "regions" {
  type = map(object({
    vpc_cidr = string
    az_count = number
  }))
  default = {
    "us-east-1" = { vpc_cidr = "10.10.0.0/16", az_count = 3 }
    "eu-west-1" = { vpc_cidr = "10.20.0.0/16", az_count = 3 }
  }
}

provider "aws" {
  alias    = "by_region"
  for_each = var.regions

  region = each.key

  default_tags {
    tags = {
      Region = each.key
    }
  }
}
```

### Selecting Provider Instances in Resources and Modules

Resources, data sources, and ephemeral resources reference a specific provider instance with bracket notation `provider = <name>.<alias>[<key>]`:

```hcl
resource "aws_kms_key" "regional" {
  for_each = var.regions
  provider = aws.by_region[each.key]

  description             = "Regional encryption key for ${each.key}"
  deletion_window_in_days = 30
}
```

Child modules declare a single `configuration_aliases` entry in `required_providers` (the module itself does not need to know how many regions exist) and receive one provider instance per `for_each` module call:

```hcl
# modules/regional_vpc/versions.tf
terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      version               = "~> 5.80"
      configuration_aliases = [aws]
    }
  }
}
```

```hcl
# root main.tf
module "vpc" {
  for_each = var.regions
  source   = "../../modules/regional_vpc"

  providers = {
    aws = aws.by_region[each.key]
  }

  cidr_block = each.value.vpc_cidr
  az_count   = each.value.az_count
}
```

## Retiring a Provider Instance Without Errors: The Two-Apply Superset Pattern

State files record the provider instance address (such as `aws.by_region["eu-west-1"]`) alongside every managed resource. When OpenTofu plans to destroy a resource, it must initialize the **exact provider instance** that owns that resource in state.

If you remove `"eu-west-1"` from `var.regions` in a single step, both the `provider "aws"` instance `aws.by_region["eu-west-1"]` and `module.vpc["eu-west-1"]` disappear simultaneously. OpenTofu aborts with:

```text
Error: Provider configuration not present
To work with module.vpc["eu-west-1"].aws_vpc.this its original provider configuration
at provider["registry.opentofu.org/hashicorp/aws"].by_region["eu-west-1"] is required,
but it has been removed.
```

### Safe Two-Apply Decommissioning

Separate the **provider instance lifecycle** from the **active workload lifecycle** using a superset variable for the provider and a subset variable for resources/modules:

```hcl
variable "provider_regions" {
  type        = set(string)
  description = "Superset of all regions that either host live resources or still have resources in state being destroyed."
  default     = ["us-east-1", "eu-west-1"]
}

variable "active_regions" {
  type        = set(string)
  description = "Subset of regions where infrastructure should exist."
  default     = ["us-east-1"]
}

provider "aws" {
  alias    = "by_region"
  for_each = var.provider_regions
  region   = each.key
}

module "vpc" {
  for_each = var.active_regions
  source   = "../../modules/regional_vpc"

  providers = {
    aws = aws.by_region[each.key]
  }
}
```

The retirement workflow takes two clean applies:

1. **Apply 1 (Destroy workloads)**: Remove `"eu-west-1"` from `active_regions` while keeping it in `provider_regions`. OpenTofu uses `aws.by_region["eu-west-1"]` to cleanly destroy all `eu-west-1` resources and remove them from state.
2. **Apply 2 (Retire provider)**: Remove `"eu-west-1"` from `provider_regions`. No state entries reference `aws.by_region["eu-west-1"]` anymore, so the provider instance retires cleanly.

> [!TIP]
> Add a `validation` rule on `active_regions` checking `length(setsubtract(var.active_regions, var.provider_regions)) == 0` so a caller can never accidentally request a region whose provider instance was not instantiated.

## Conditional Creation with `lifecycle.enabled` (OpenTofu 1.11+)

Historically, toggling a single resource or module on or off required `count = var.enable_waf ? 1 : 0`. That forced every downstream reference to use `aws_wafv2_web_acl.this[0].arn` or `one(aws_wafv2_web_acl.this[*].arn)` and turned simple singletons into list types in state.

OpenTofu 1.11 introduces `enabled` inside the `lifecycle` block for `resource`, `data`, `ephemeral`, and `module` blocks. Placing `enabled` inside `lifecycle` avoids colliding with provider resource arguments that happen to be named `enabled` (such as `aws_s3_bucket_lifecycle_configuration` rules).

### Using `enabled` on Resources, Data Sources, and Modules

```hcl
variable "create_waf" {
  type    = bool
  default = false
}

data "aws_wafv2_ip_set" "allowlist" {
  name  = "corporate-egress"
  scope = "REGIONAL"

  lifecycle {
    enabled = var.create_waf
  }
}

resource "aws_wafv2_web_acl" "edge" {
  name  = "edge-acl"
  scope = "REGIONAL"

  default_action {
    allow {}
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "edge-acl"
    sampled_requests_enabled   = true
  }

  lifecycle {
    enabled = var.create_waf
  }
}

module "waf_logging" {
  source = "../../modules/waf_logging"

  lifecycle {
    enabled = var.create_waf
  }

  web_acl_arn = aws_wafv2_web_acl.edge.arn
}
```

When `var.create_waf` is `false`:
- `data.aws_wafv2_ip_set.allowlist` is not queried during plan or apply.
- `aws_wafv2_web_acl.edge` is absent from state (or destroyed if it previously existed).
- `module.waf_logging` is skipped completely, so `aws_wafv2_web_acl.edge.arn` is never evaluated inside the disabled module.

When `var.create_waf` is `true`, references use direct singleton syntax (`aws_wafv2_web_acl.edge.arn`), with no `[0]` index anywhere.

### Referencing Conditionally Enabled Resources From Always-Enabled Blocks

If an *always-enabled* output or resource needs to read an attribute from a conditionally enabled resource, guard the reference with a conditional or `try()` because a disabled resource evaluates to `null`:

```hcl
output "waf_acl_arn" {
  value       = var.create_waf ? aws_wafv2_web_acl.edge.arn : null
  description = "ARN of the WAF Web ACL, or null when WAF is disabled."
}
```

### Migrating From `count` Toggle to `lifecycle.enabled`

Existing configurations using `count = var.create_waf ? 1 : 0` store the instance in state at index `[0]` (for example `aws_wafv2_web_acl.edge[0]`). Switching directly to `lifecycle.enabled` changes the state address to the unindexed `aws_wafv2_web_acl.edge`. Pair the change with a `moved` block so OpenTofu migrates the state without replacing the resource:

```hcl
moved {
  from = aws_wafv2_web_acl.edge[0]
  to   = aws_wafv2_web_acl.edge
}
```

### Constraints and Failure Modes

1. **Mutually exclusive with `count` and `for_each`**: A block cannot combine `lifecycle { enabled = ... }` with `count` or `for_each`. Use `for_each` with a filtered map (`{ for k, v in var.items : k => v if v.enabled }`) when toggling individual elements of a collection.
2. **Non-boolean or unknown `enabled` expressions**: `enabled` must evaluate to a `bool` (`true` or `false`). Passing `null` or a string fails type validation; if `enabled` depends on a value that is `(known after apply)`, OpenTofu may defer downstream planning until the boolean resolves.
3. **Dropping provider `for_each` keys prematurely**: Removing a key from `provider` `for_each` in the same apply that destroys its resources always fails with `Provider configuration not present`. Always use the two-apply superset pattern.
