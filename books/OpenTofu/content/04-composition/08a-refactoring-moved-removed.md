---
title: 'Refactoring Without Replacement: moved, removed and Deprecations'
---

# Refactoring Without Replacement: moved, removed and Deprecations

OpenTofu tracks infrastructure by comparing **configuration addresses** (the resource and module paths in `.tf`/`.tofu` files) against **state addresses** (the paths recorded in the state file). When you rename a resource, convert `count` to `for_each`, or extract resources into a child module, OpenTofu sees the old address disappear and the new address appear. Without explicit refactoring directives, `tofu plan` proposes destroying live production infrastructure and recreating it from scratch.

Declarative `moved`, `removed`, and `deprecated` constructs let you evolve configurations and module APIs safely through normal Git pull requests and CI/CD pipelines—replacing brittle, manual `tofu state mv` and `tofu state rm` commands.

## How `moved` Blocks Rewrite State Addresses

A `moved` block instructs OpenTofu during `tofu plan` and `tofu apply` to update an existing state object's address from `from` to `to` before computing the diff. If the underlying resource attributes match, the plan reports zero creates and zero destroys.

### Renaming a Resource or Changing `count` to `for_each`

```hcl
# Before:
# resource "aws_s3_bucket" "logs" {
#   count  = 2
#   bucket = "acme-logs-${count.index}"
# }

# After:
locals {
  log_buckets = {
    app   = "acme-logs-0"
    audit = "acme-logs-1"
  }
}

resource "aws_s3_bucket" "archive" {
  for_each = local.log_buckets
  bucket   = each.value
}

moved {
  from = aws_s3_bucket.logs[0]
  to   = aws_s3_bucket.archive["app"]
}

moved {
  from = aws_s3_bucket.logs[1]
  to   = aws_s3_bucket.archive["audit"]
}
```

### Moving Resources Into or Between Modules

When extracting inline root resources into a child module (or splitting one module into two), `moved` blocks map across module boundaries:

```hcl
module "network" {
  source = "../../modules/network"
  name   = "prod"
}

moved {
  from = aws_vpc.main
  to   = module.network.aws_vpc.this
}

moved {
  from = aws_subnet.private
  to   = module.network.aws_subnet.private
}
```

Notice that moving an entire indexed resource (`aws_subnet.private` with `for_each` or `count`) preserves all element keys automatically when both `from` and `to` use the same indexing scheme.

### Chaining `moved` Blocks Across Releases

If a resource is refactored multiple times (`A -> B` in v1.1, then `B -> C` in v1.2), keep both `moved` blocks or chain them (`A -> B` and `B -> C`):

```hcl
moved {
  from = aws_security_group.web
  to   = aws_security_group.ingress
}

moved {
  from = aws_security_group.ingress
  to   = module.edge.aws_security_group.ingress
}
```

> [!IMPORTANT]
> Never delete `moved` blocks from a shared module until every downstream environment (dev, staging, prod, and any external consumers) has applied a version containing them. If `prod` jumps directly from v1.0 to v1.3 and the `moved` block was deleted in v1.3, `prod` will destroy and recreate the resource. For public or multi-team modules, keep `moved` blocks until the next major breaking release.

### Constraints on `moved`

- Both `from` and `to` must refer to the **same resource type** (for example, you cannot `moved` an `aws_s3_bucket_object` to an `aws_s3_object`; that requires `removed` + `import`).
- `moved` blocks can only target addresses within the current module or its direct/nested child modules; a child module cannot move a resource out to its parent.
- `moved` cannot reference dynamic expressions (`var`, `local`, `each`); addresses must be static literal paths.

## Detaching State Safely with `removed`

Introduced in OpenTofu 1.7, the `removed` block lets you drop a resource or module from OpenTofu management without running `tofu state rm` manually from a developer laptop. This is essential when handing a resource off to another state file, migrating to a different provider resource type, or retiring legacy state entries that must remain running in the cloud.

### Retaining Infrastructure (`destroy = false`)

To remove a resource from state while keeping the live cloud object intact, delete the `resource` block and add a `removed` block with `destroy = false`:

```hcl
removed {
  from = aws_iam_role.legacy_ci

  lifecycle {
    destroy = false
  }
}
```

During `tofu plan`, OpenTofu clearly reports:

```text
  # aws_iam_role.legacy_ci will no longer be managed by OpenTofu, but will not be destroyed
  # (destroy = false is set in the lifecycle block)
```

Once applied, the resource is gone from the state file, and you can delete the `removed` block in a follow-up commit (subject to the same multi-environment rollout rule as `moved`).

### Controlled Destruction (`destroy = true`)

Setting `destroy = true` explicitly signals intent to destroy the removed resource and allows attaching a `provisioner` (for example, a cleanup hook) or `connection` block inside `removed` when the resource block itself is already gone from the codebase.

> [!CAUTION]
> If the target resource has `prevent_destroy = true` in state or is referenced by a `removed` block with `destroy = false` while other live resources still depend on its attributes, `tofu plan` will fail until you remove those references or switch to data sources.

### Transferring Ownership Between Two State Files

Splitting a monolithic state into smaller state files combines `removed` in the old root with an `import` block (covered in [Provisioners and Importing Existing Infrastructure](10-provisioners-and-import.md)) in the new root:

1. **New root**: Add the `resource` block and an `import` block targeting the existing cloud resource ID, then run `tofu apply`. Both states temporarily track the object, which is safe as long as the old root does not modify it.
2. **Old root**: Delete the `resource` block, add a `removed` block with `lifecycle { destroy = false }`, and run `tofu apply`.
3. **Cleanup**: Remove the `import` and `removed` blocks once all environments have converged.

## Deprecating Variables and Outputs Without Breaking Callers

Module maintainers frequently need to rename variables, consolidate flat inputs into objects, or retire legacy outputs. Deleting them outright breaks every consumer on upgrade. OpenTofu supports the `deprecated` meta-attribute on both `variable` and `output` blocks.

### Variable Deprecation

Assigning a non-empty string to `deprecated` emits a compiler warning whenever a caller explicitly sets that variable (via a `module` block, `.tfvars`, or `-var`), while leaving callers who do not set it completely silent:

```hcl
variable "instance_type" {
  type        = string
  default     = null
  description = "Legacy single-string instance type."
  deprecated  = "Use 'compute.instance_type' instead. 'instance_type' will be removed in v3.0.0."
}

variable "compute" {
  type = object({
    instance_type = optional(string, "t4g.medium")
    min_size      = optional(number, 2)
  })
  default     = {}
  description = "Compute sizing configuration."
}

locals {
  effective_instance_type = coalesce(var.instance_type, var.compute.instance_type)
}
```

### Output Deprecation

Similarly, adding `deprecated` to an `output` block emits a warning only when a downstream configuration actually references `module.<name>.<output>`:

```hcl
output "endpoint_url" {
  value       = "https://${aws_lb.this.dns_name}"
  description = "Primary HTTPS endpoint."
}

output "lb_dns" {
  value       = aws_lb.this.dns_name
  description = "Legacy raw DNS name."
  deprecated  = "Use 'endpoint_url' instead; 'lb_dns' will be removed in v3.0.0."
}
```

> [!TIP]
> Always include three things in a `deprecated` message: what is deprecated, the exact replacement symbol, and the target major version for removal. Warnings surface directly in CI `tofu plan` output, giving teams time to migrate before a breaking major release.

## Refactoring Failure Modes

1. **Implicit destroy-and-recreate on rename**: Refactoring a stateful resource (RDS database, KMS key, S3 bucket, VPC) without a `moved` block shows `1 to add, 1 to destroy` in `tofu plan`. Always inspect plan summaries for unexpected destroys before approving applies.
2. **Premature cleanup of `moved` / `removed` blocks**: Deleting refactoring blocks right after applying to `dev` breaks `staging` and `prod` when those environments pull the main branch. Gate deletion on confirmation that every environment's state has converged.
3. **Cross-type refactors with `moved`**: Attempting to `moved` between two different resource types (such as `aws_instance` to `aws_launch_template`, or `null_resource` to `terraform_data`) fails validation. Use `removed { lifecycle { destroy = false } }` plus `import` instead.
4. **Silently ignored deprecations**: Setting `deprecated` on a variable without making its `default = null` and wiring a `coalesce()` fallback can cause callers who migrate to the new variable to still trigger the old default or collide with validation rules.
