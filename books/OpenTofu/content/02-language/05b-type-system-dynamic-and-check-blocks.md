---
title: Type System Depth, Dynamic Blocks, and Continuous Checks
---

# Type System Depth, Dynamic Blocks, and Continuous Checks

OpenTofu's static and runtime safety rests on three mechanisms: a structural-versus-collection type system that normalizes inputs at module boundaries, `dynamic` blocks that generate repeated nested configuration blocks from typed data, and a four-stage assertion pipeline that separates hard deployment blockers from non-blocking operational checks.

## Structural vs Collection Types

HCL distinguishes **collection** types (homogeneous elements) from **structural** types (heterogeneous, position- or key-defined elements):

| Category | Types | Element Rules | Typical Use |
| :--- | :--- | :--- | :--- |
| Primitive | `string`, `number`, `bool` | Scalar values; `null` represents absence | Flags, ports, names |
| Collection | `list(T)`, `map(T)`, `set(T)` | Every element must share type `T` | Homogeneous subnets, tags, rules |
| Structural | `object({...})`, `tuple([...])` | Each attribute or index has its own type | Module configs, mixed records |
| Dynamic | `any` | Accepts any type; defers unification | Generic pass-throughs (avoid in public APIs) |

When a value crosses a `variable` boundary, OpenTofu unifies and coerces it to match the declared constraint. For example, passing a `tuple([string, number])` into a `list(string)` variable coerces the `number` to `string` (`"443"`). Conversely, passing a `list(string)` into a `set(string)` deduplicates elements and discards ordering.

### Optional Attributes and Defaults in Objects

Modern modules use `optional(type)` and `optional(type, default)` inside `object(...)` constraints to provide clean defaults without forcing callers to repeat boilerplate:

```hcl
variable "ingress_rules" {
  type = map(object({
    port        = number
    protocol    = optional(string, "tcp")
    cidr_blocks = optional(list(string), ["10.0.0.0/8"])
    description = optional(string) # defaults to null when omitted
    rate_limit = optional(object({
      requests_per_second = number
      burst               = optional(number, 50)
    }))
  }))
}
```

Two rules govern `optional()` defaults:

1. **Omitted vs explicit `null`**: If a caller omits `protocol`, OpenTofu substitutes `"tcp"`. If a caller explicitly passes `protocol = null`, OpenTofu **also** substitutes `"tcp"` when a default is specified—unlike older workarounds using `coalesce()`.
2. **Nested `optional(object({...}))`**: If the outer `rate_limit` key is omitted, `rate_limit` itself is `null` (its inner `burst` default does not materialize a phantom object). When the caller provides `rate_limit = { requests_per_second = 100 }`, OpenTofu populates `burst = 50`.

> [!WARNING]
> Avoid `type = any` on public module variables. Using `any` disables static type checking at `tofu validate`, hides typos in nested keys until a provider rejects them during `tofu apply`, and prevents downstream expressions from knowing attribute types at plan time.

## Generating Nested Blocks with dynamic

Many provider resources accept repeated nested blocks (`ingress`, `egress`, `setting`, `lifecycle_rule`) rather than list-of-object attributes. The `dynamic` block iterates over a collection or map and synthesizes one nested block per element:

```hcl
resource "aws_security_group" "service" {
  name        = "service-sg"
  description = "Service ingress rules"
  vpc_id      = var.vpc_id

  dynamic "ingress" {
    for_each = var.ingress_rules
    iterator = rule

    content {
      description = rule.value.description
      from_port   = rule.value.port
      to_port     = rule.value.port
      protocol    = rule.value.protocol
      cidr_blocks = rule.value.cidr_blocks
    }
  }
}
```

Key mechanics of `dynamic` blocks:

- **`for_each`**: Accepts any `map`, `set`, or `list`. Using a `map` (such as `var.ingress_rules`) is preferred over a `list` because map keys give stable identifiers in diffs.
- **`iterator`**: Renames the loop variable inside `content` from the block label (`ingress.key` / `ingress.value`) to a clearer domain name (`rule.key` / `rule.value`).
- **Conditional inclusion**: Passing `for_each = var.enable_access_logs ? [1] : []` renders the nested block zero or one time without duplicating the parent resource.

### Flattening Nested Loops

Nested `dynamic` blocks inside `dynamic` blocks quickly become unreadable and hard to diff. When generating a matrix of nested blocks (for example, multiple ports across multiple CIDR groups), flatten the data structure in `locals` first using `flatten()`:

```hcl
locals {
  flattened_rules = flatten([
    for svc_name, svc in var.services : [
      for port in svc.ports : {
        key         = "${svc_name}-${port}"
        port        = port
        cidr_blocks = svc.cidr_blocks
        description = "Allow ${svc_name} on ${port}"
      }
    ]
  ])
}

resource "aws_security_group" "matrix" {
  name   = "matrix-sg"
  vpc_id = var.vpc_id

  dynamic "ingress" {
    for_each = { for r in local.flattened_rules : r.key => r }
    iterator = rule
    content {
      description = rule.value.description
      from_port   = rule.value.port
      to_port     = rule.value.port
      protocol    = "tcp"
      cidr_blocks = rule.value.cidr_blocks
    }
  }
}
```

## Four-Stage Validation and Continuous Checks

OpenTofu enforces invariants across four distinct lifecycle stages, separating hard deployment gates from non-blocking operational verification:

![HCL validation, precondition, postcondition, and continuous check lifecycle showing stages 1 to 3 as hard errors and stage 4 check blocks as non-blocking warnings.](../../images/diagram-opentofu-checks-lifecycle.svg)

| Stage | Construct | Evaluation Timing | On Failure | Scope |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `validation` | Input evaluation (before graph operations) | Hard error | Input `variable` blocks |
| 2 | `precondition` | Before resource/data read or mutation | Hard error | `resource`, `data`, `output` `lifecycle` |
| 3 | `postcondition` | After resource/data read or mutation | Hard error | `resource`, `data` `lifecycle` (with `self`) |
| 4 | `check` + `assert` | End of `plan` and `apply` | Warning (non-blocking) | Top-level infrastructure health |

### Stage 1: Variable Validation

`validation` blocks reject malformed inputs before OpenTofu plans resource changes. Modern OpenTofu allows `validation` conditions to reference other variables, `locals`, and `data` sources in addition to `var.<name>`, enabling cross-field checks such as verifying that `var.max_capacity >= var.min_capacity`:

```hcl
variable "min_capacity" {
  type    = number
  default = 2
}

variable "max_capacity" {
  type    = number
  default = 6

  validation {
    condition     = var.max_capacity >= var.min_capacity
    error_message = "max_capacity must be greater than or equal to min_capacity."
  }
}
```

### Stages 2 and 3: Preconditions and Postconditions

`precondition` and `postcondition` blocks live inside a `lifecycle` block on a `resource`, `data` source, or `output` (for `precondition` only). Use `precondition` to verify upstream assumptions before mutating infrastructure, and `postcondition` to verify properties of the created or read object via `self`:

```hcl
resource "aws_ebs_volume" "data" {
  availability_zone = var.az
  size              = var.size_gb
  encrypted         = var.encrypt_volume

  lifecycle {
    precondition {
      condition     = var.size_gb >= 100
      error_message = "Production data volumes must be at least 100 GiB."
    }

    postcondition {
      condition     = self.encrypted == true
      error_message = "Volume encryption must be enabled after provisioning."
    }
  }
}
```

> [!IMPORTANT]
> A `postcondition` failure occurs **after** the cloud API has already created or modified the resource. OpenTofu records the new resource in state and then aborts the run with an error so the next run or operator must remediate it.

### Stage 4: Continuous Checks

`check` blocks are top-level assertions evaluated at the end of both `tofu plan` and `tofu apply`. Unlike stages 1–3, a failed `assert` inside a `check` block emits a **warning** rather than aborting the run.

A `check` block can declare its own **scoped `data` source** that exists solely for verification and cannot be referenced by resources outside the `check` block:

```hcl
check "api_health_endpoint" {
  data "http" "health" {
    url = "https://${aws_lb.api.dns_name}/healthz"

    request_headers = {
      Accept = "application/json"
    }
  }

  assert {
    condition     = data.http.health.status_code == 200
    error_message = "API health endpoint returned ${data.http.health.status_code}, expected 200."
  }
}
```

Because `check` blocks run on every `plan` as well as `apply`, scheduled drift-detection plans automatically surface expired certificates, degraded health endpoints, or out-of-band configuration changes without halting unrelated infrastructure updates.

## Failure Modes and Operational Traps

### Sensitive or Unknown Values in dynamic for_each

OpenTofu prohibits `sensitive` values in any `for_each` argument, including `dynamic` blocks, because `for_each` keys appear in plaintext inside plan output and state addresses. If you need to generate nested blocks from sensitive data (such as secret environment variables), pass non-sensitive keys into `for_each` and look up the sensitive values inside `content`:

```hcl
locals {
  secret_names = toset(keys(nonsensitive(var.secret_map)))
}

resource "aws_ecs_task_definition" "app" {
  # ...
  dynamic "secrets" {
    for_each = local.secret_names
    content {
      name      = secrets.value
      valueFrom = var.secret_map[secrets.value]
    }
  }
}
```

### Silent Degradation in check Blocks

Because `check` failures emit warnings, CI/CD pipelines that only inspect exit codes (`0` vs non-zero) will treat a failing `check` as a green deployment. When a `check` block validates critical SLOs or compliance invariants in automation, parse `tofu plan -json` or `tofu apply -json` for `"@level": "warn"` diagnostics and route them to alerting or policy gates.

### Scoped Data Source Errors During Initial Provisioning

On a greenfield `tofu plan` before `aws_lb.api` exists, the scoped `data "http" "health"` URL is unknown, so OpenTofu defers the `check` evaluation until `apply` completes. However, if the `data` source fails during `apply` (for instance, DNS has not propagated yet or a security group blocks the runner), OpenTofu reports a warning rather than failing the apply—pair `check` blocks with retry-capable data sources or dedicated readiness probes when strict synchronous gating is required.
