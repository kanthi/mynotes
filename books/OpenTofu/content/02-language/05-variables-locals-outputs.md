---
title: Variables, Locals, and Outputs
---

# Variables, Locals, and Outputs

Clean module interfaces rely on three constructs: **input variables** (`var.*`) as the public API, **locals** (`local.*`) for internal transformation and deduplication, and **outputs** (`output.*`) to expose computed attributes to callers or CLI consumers.

![OpenTofu variable precedence and module dataflow from defaults, TF_VAR, tfvars, and CLI flags through var, local, resource, and output.](../../images/diagram-opentofu-hcl-dataflow.svg)

## Input Variables (`variable`)

A `variable` block defines a typed parameter with optional defaults, validation rules, and sensitivity controls:

```hcl
variable "cluster_config" {
  type = object({
    name              = string
    min_nodes         = number
    max_nodes         = number
    enable_encryption = optional(bool, true)
  })
  description = "Kubernetes cluster sizing and security settings."
  nullable    = false

  validation {
    condition     = var.cluster_config.max_nodes >= var.cluster_config.min_nodes
    error_message = "max_nodes must be greater than or equal to min_nodes."
  }
}

variable "db_master_password" {
  type        = string
  description = "Initial database administrator password."
  sensitive   = true
  ephemeral   = true
}
```

Key attributes for production hardening:
- **`nullable = false`**: Prevents a caller passing `null` from overriding `default` with `null`, which otherwise causes downstream `null` dereference errors.
- **`validation` blocks**: Fail fast during `tofu validate` and `tofu plan` before any API call is attempted. In OpenTofu 1.9+, `validation` conditions can reference other `var.*` and `local.*` values to enforce cross-variable invariants.
- **`sensitive = true`**: Redacts the value from CLI plan/apply output (note: non-ephemeral sensitive values are still stored in state unless state encryption is enabled).
- **`ephemeral = true`** (OpenTofu 1.10+): Marks a variable as transient so it is never persisted in state or plan files at all; see [Ephemeral Values and Write-Only Attributes](../05-confidence/12a-ephemeral-values-and-write-only-attributes.md).

## Variable Precedence Rules

When a root module variable is set in multiple places, OpenTofu resolves the value in strict order from **lowest to highest precedence**:

1. `default` attribute inside the `variable` block
2. Environment variables (`TF_VAR_<name>`)
3. `terraform.tfvars` or `terraform.tfvars.json` (if present)
4. `*.auto.tfvars` or `*.auto.tfvars.json` (loaded in lexical filename order)
5. `-var` and `-var-file` CLI flags (in the order passed on the command line; last wins)

```bash
# Example: override environment-specific file with an explicit CLI flag
export TF_VAR_region="us-west-2"
tofu plan -var-file="env/prod.tfvars" -var="region=us-east-1"
# Result: var.region resolves to "us-east-1"
```

> [!NOTE]
> When setting complex types (lists, maps, objects) via `TF_VAR_*`, pass valid JSON or HCL syntax in the environment variable, such as `export TF_VAR_tags='{"env":"prod","owner":"platform"}'`.

## Early Evaluation in OpenTofu

OpenTofu evaluates `var.*` and `local.*` early—before initializing backends or downloading modules—when those expressions do not depend on `resource` or `data` blocks. This enables native parameterization of `terraform.backend` and `module` sources without external wrapper scripts:

```hcl
variable "env" {
  type = string
}

locals {
  module_ref = var.env == "prod" ? "v2.4.0" : "v2.5.0-rc1"
}

module "network" {
  source = "git::https://github.com/acme/tf-modules.git//network?ref=${local.module_ref}"
}
```

## Locals (`locals`)

`locals` compute derived values once and keep `resource` blocks readable. Use them to normalize inputs, construct `for_each` maps, and centralize naming/tagging conventions:

```hcl
locals {
  name_prefix = "${var.cluster_config.name}-${var.env}"

  common_tags = {
    Environment = var.env
    Cluster     = var.cluster_config.name
    ManagedBy   = "opentofu"
  }

  # Normalize a list of CIDR strings into a stable map for for_each
  subnet_map = {
    for idx, cidr in var.private_cidrs :
    "subnet-${idx}" => {
      cidr = cidr
      az   = var.availability_zones[idx % length(var.availability_zones)]
    }
  }
}
```

Avoid creating one-line `locals` that simply rename a variable (`vpc_cidr = var.vpc_cidr`) without adding structure or transformation; unnecessary indirection obscures dataflow.

## Outputs (`output`)

`output` blocks export values from a child module to its parent (`module.network.vpc_id`) or from a root module to CLI/CI consumers:

```hcl
output "cluster_endpoint" {
  value       = aws_eks_cluster.main.endpoint
  description = "Control plane API server URL."

  precondition {
    condition     = startswith(aws_eks_cluster.main.endpoint, "https://")
    error_message = "Cluster endpoint must use HTTPS."
  }
}

output "kubeconfig_raw" {
  value     = local.kubeconfig
  sensitive = true
}
```

In CI/CD pipelines, extract root outputs cleanly in machine-readable JSON:

```bash
tofu output -json | jq -r '.cluster_endpoint.value'
```

## Common Dataflow Failure Modes

1. **Precedence Surprises with `*.auto.tfvars`**: A forgotten `dev.auto.tfvars` file in the working directory silently overrides `TF_VAR_*` environment variables set by CI. Audit `*.auto.tfvars` files in `.gitignore` or pass explicit `-var-file` flags in automation.
2. **`nullable = true` Breaking `default`**: By default, `nullable` is `true`. If a parent module passes `my_var = var.optional_override` where `var.optional_override` is `null`, the child module receives `null` instead of its `default` value. Set `nullable = false` whenever a variable must always hold a concrete value.
3. **Secret Leakage in `locals` and `outputs`**: Assigning a `sensitive = true` variable into a non-sensitive `output` fails at plan time, but interpolating it into a resource tag or non-ephemeral attribute writes it in plaintext to state. Combine `sensitive = true`, `ephemeral = true` (where supported), and client-side state encryption.
4. **Validation Referencing Unknowns**: A `variable` `validation` block must evaluate during `plan`. If a cross-variable check references a `local` that depends on a `data` source or `resource` attribute unknown until `apply`, OpenTofu rejects the configuration. Keep `validation` rules pure functions of `var.*` and static `locals`.

For module composition patterns using these inputs and outputs, see [Modules](../04-composition/08-modules.md) and [HCL Syntax and Language Fundamentals](04-hcl-syntax.md).
