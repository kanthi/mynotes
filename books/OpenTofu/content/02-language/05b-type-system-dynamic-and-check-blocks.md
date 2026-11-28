---
title: Type System Depth, Dynamic Blocks, and Continuous Checks
---

# Type System Depth, Dynamic Blocks, and Continuous Checks

Simple modules pass strings and numbers. Real modules accept structured maps of optional attributes, iterate safely without index-shift destruction, unwrap messy JSON with `try()`, and verify live assumptions with `precondition`, `postcondition`, and continuous `check` blocks. This chapter covers the language mechanics in OpenTofu 1.13.2 that keep complex HCL predictable.

![HCL validation, precondition, postcondition, and continuous check lifecycle showing stages 1 to 3 as hard errors and stage 4 check blocks as non-blocking warnings.](../../images/diagram-opentofu-checks-lifecycle.svg)

## Learning goals

- Model structured inputs with `object(...)`, `optional(...)`, and explicit collection conversions
- Avoid index-shift destruction by choosing `for_each` over `count` for keyed resources
- Generate nested blocks with `dynamic` without sacrificing plan readability
- Use `try()` and `can()` cleanly for defensive lookups and input validation
- Enforce hard resource invariants (`precondition` / `postcondition`) and non-blocking operational probes (`check`)

## HCL Type System in Depth

HCL evaluates expressions into three categories of types:

| Category | Types | Behaviour |
|----------|-------|-----------|
| Primitive | `string`, `number`, `bool` | Coerce automatically in simple cases (`"10"` to `10`), unless strict conversion is requested |
| Collection | `list(T)`, `set(T)`, `map(T)` | Homogeneous elements of type `T`; `set` is unordered and deduplicated |
| Structural | `tuple([T1, T2])`, `object({ k = T1 })` | Heterogeneous fixed positions or named attributes |

Two special pseudo-types appear in module interfaces: `any` (a wildcard placeholder resolved at call time) and `null` (absence of a value, compatible with any type when `nullable = true`).

### Structural Objects and `optional()` Attributes

Unstructured `map(any)` inputs push validation bugs into resource blocks. An `object` type with `optional(type, default)` gives callers a clean schema where omitted fields receive deterministic defaults:

```hcl
variable "services" {
  description = "Map of service definitions keyed by short service slug."
  type = map(object({
    port        = number
    protocol    = optional(string, "https")
    public      = optional(bool, false)
    health_path = optional(string, "/healthz")
    tags        = optional(map(string), {})
  }))

  validation {
    condition     = alltrue([for _, svc in var.services : svc.port >= 1 && svc.port <= 65535])
    error_message = "Every service port must be between 1 and 65535."
  }
}
```

When a caller passes `{ api = { port = 8443 } }`, OpenTofu normalizes `var.services["api"]` so `protocol` is `"https"`, `public` is `false`, `health_path` is `"/healthz"`, and `tags` is `{}`. Even if a caller explicitly passes `protocol = null`, the two-argument `optional(string, "https")` replaces `null` with `"https"`. Omit the second argument (`optional(string)`) only when `null` itself carries distinct meaning.

### Type Normalization and `convert()`

Functions such as `jsondecode()` and `yamldecode()` return structural types (`object` or `tuple`) whose exact shape depends on the input string. Passing them into resources or `for_each` often fails because OpenTofu sees an unknown or mismatched type constraint.

- `tolist()`, `toset()`, and `tomap()` normalize tuples/objects into homogeneous collections.
- `tostring()`, `tonumber()`, and `tobool()` coerce primitives explicitly.
- In OpenTofu 1.13.2, `convert(value, type_constraint)` converts dynamic data (such as a decoded JSON blob) into an exact structural type at evaluation time, as covered in [convert and the assume Functions](05a-convert-and-assume-functions.md).

## `for_each` vs `count` Pitfalls

Both `count` and `for_each` replicate resources and modules, but they store instances under completely different state addresses:

- `count` addresses instances by **integer index**: `aws_subnet.private[0]`, `aws_subnet.private[1]`, `aws_subnet.private[2]`.
- `for_each` addresses instances by **string key**: `aws_subnet.private["eu-west-1a"]`, `aws_subnet.private["eu-west-1b"]`.

### Why `count` Over a List Causes Cascading Destruction

Suppose you define subnets with `count = length(var.cidrs)` and `var.cidrs = ["10.0.1.0/24", "10.0.2.0/24", "10.0.3.0/24"]`. Removing `"10.0.1.0/24"` from the front shifts index `1` to `0` and `2` to `1`. OpenTofu plans to **destroy and recreate** two live subnets just because their array positions moved.

Use `count` only for:

1. Boolean feature toggles (`count = var.enabled ? 1 : 0`) — though in OpenTofu 1.13.2, the native `enabled` meta-argument ([Provider Instances and enabled](../04-composition/09a-provider-instances-and-enabled.md)) is cleaner and avoids `[0]` indexing.
2. Identical, stateless workers where any index is interchangeable.

Use `for_each` for everything with identity: subnets, buckets, IAM roles, DNS records, and customer tenants.

### Common `for_each` Traps

1. **Sensitive keys are forbidden.** OpenTofu refuses `for_each = var.sensitive_map` because instance keys appear in state addresses, plans, and logs. Put non-sensitive identifiers in the keys and keep secrets in the map's values (or use `ephemeral` values as shown in [Ephemeral Values and Write-Only Attributes](../05-confidence/12a-ephemeral-values-and-write-only-attributes.md)).
2. **Unknown keys abort planning.** Keys passed to `for_each` must be known during `tofu plan`. If a key comes from an uncreated resource attribute, move the key into variables/locals or apply the upstream resource first.
3. **Lists must become sets or maps.** `for_each` accepts only a `set(string)` or `map(any)`. Convert lists with `toset(var.names)` or project a list of objects into a map: `{ for item in var.items : item.name => item }`.

### Migrating From `count` to `for_each` Without Replacement

Never switch `count` to `for_each` directly on live infrastructure without `moved` blocks ([Refactoring Without Replacement](../04-composition/08a-refactoring-moved-removed.md)). Map each old numeric index to its new string key:

```hcl
moved {
  from = aws_subnet.private[0]
  to   = aws_subnet.private["eu-west-1a"]
}

moved {
  from = aws_subnet.private[1]
  to   = aws_subnet.private["eu-west-1b"]
}
```

## Dynamic Blocks

A `dynamic` block generates repeated nested configuration blocks inside a resource, data source, or provider block:

```hcl
variable "ingress_rules" {
  type = list(object({
    description = string
    port        = number
    cidrs       = list(string)
  }))
}

resource "aws_security_group" "app" {
  name   = "app-sg"
  vpc_id = var.vpc_id

  dynamic "ingress" {
    for_each = var.ingress_rules
    iterator = rule

    content {
      description = rule.value.description
      from_port   = rule.value.port
      to_port     = rule.value.port
      protocol    = "tcp"
      cidr_blocks = rule.value.cidrs
    }
  }
}
```

Setting `iterator = rule` avoids repeating `ingress.value` inside `content` (especially helpful when nesting a second `dynamic` block inside the first).

> [!TIP]
> Do not turn every fixed nested block into a `dynamic` block just to look DRY. If a resource always has one or two static blocks, writing them out directly makes `tofu plan` diffs and `git blame` far easier to audit. Reserve `dynamic` for genuine caller-driven lists of nested blocks—and prefer standalone child resources (like `aws_vpc_security_group_ingress_rule`) over inline nested blocks whenever the provider offers them, because standalone resources can be added or removed independently without modifying the parent resource.

## Defensive Expressions: `try()` and `can()`

External JSON/YAML payloads and optional deep objects often have missing keys. Before `try()`, authors wrote deeply nested `lookup(lookup(obj, "a", {}), "b", "default")` chains.

`try(expr1, expr2, ...)` evaluates arguments left to right and returns the first expression that succeeds without an evaluation error:

```hcl
locals {
  raw_config = jsondecode(file("${path.module}/config.json"))
  log_level  = try(local.raw_config.observability.logging.level, "info")
  timeout_ms = try(tonumber(local.raw_config.http.timeout_ms), 3000)
}
```

`can(expr)` returns `true` if `expr` evaluates without error and `false` otherwise. It belongs almost exclusively inside `validation`, `precondition`, and `postcondition` blocks:

```hcl
variable "cidr_block" {
  type = string

  validation {
    condition     = can(cidrhost(var.cidr_block, 0))
    error_message = "cidr_block must be a valid IPv4 or IPv6 CIDR range."
  }
}
```

> [!WARNING]
> Do not wrap large multi-line expressions in `try(..., null)`. `try()` catches **all** evaluation errors—including a typo in an attribute name (`var.sevrice.port`)—and silently falls back to `null` instead of failing loudly. Keep the expression inside `try()` as small as possible, typically a single attribute path or parse function.

## Preconditions and Postconditions

Variable `validation` checks inputs in isolation. Resource `lifecycle` conditions check cross-resource and live-attribute invariants.

- **`precondition`** runs **before** OpenTofu plans or creates/updates the resource (and before reading a data source). It can reference variables, locals, and other resources or data sources.
- **`postcondition`** runs **after** the resource or data source is read or applied, and has access to `self`—the final attributes returned by the provider.

```hcl
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  lifecycle {
    postcondition {
      condition     = self.architecture == "x86_64"
      error_message = "Selected AMI must match x86_64 architecture."
    }
  }
}

resource "aws_instance" "worker" {
  ami           = data.aws_ami.ubuntu.id
  instance_type = var.instance_type
  subnet_id     = var.subnet_id

  lifecycle {
    precondition {
      condition     = contains(["t3.medium", "m7i.large"], var.instance_type)
      error_message = "Worker instance_type must be an approved family."
    }

    postcondition {
      condition     = self.private_ip != ""
      error_message = "Instance must receive a private IP in the target subnet."
    }
  }
}
```

Outputs can also declare a `precondition` block to enforce module return contracts before downstream callers consume them.

## Continuous Validation with `check` Blocks

`validation`, `precondition`, and `postcondition` are hard gates: if any evaluates to `false`, `tofu plan` or `tofu apply` aborts with a non-zero exit code. Sometimes you want to assert an operational truth—such as "the deployed endpoint returns HTTP 200" or "the TLS certificate expires in more than 14 days"—without blocking an unrelated apply that is fixing the outage.

A `check` block runs at the end of every `tofu plan` and `tofu apply` and emits a **warning** rather than an error when an `assert` fails:

```hcl
check "service_health_endpoint" {
  data "http" "health" {
    url = "https://${aws_lb.api.dns_name}/healthz"
  }

  assert {
    condition     = data.http.health.status_code == 200
    error_message = "API health endpoint returned ${data.http.health.status_code} instead of 200."
  }
}
```

Key rules for `check` blocks:

1. A `data` block nested inside `check` is **scoped exclusively to that `check` block**. Other resources cannot reference `data.http.health`, and failures inside that scoped `data` block become check warnings instead of aborting the run.
2. `check` blocks are evaluated last, after resource changes are planned or applied.
3. Because failures produce warnings rather than errors, `check` blocks fit scheduled drift-detection pipelines and post-deploy verification without trapping operators during incident recovery.

## Hands-on Lab: Local Type Normalization, `dynamic` Rules, and `check`

You can test every concept in this chapter locally with `hashicorp/random` and OpenTofu 1.13.2 without cloud credentials. Create `main.tf` in a fresh directory:

```hcl
terraform {
  required_version = "~> 1.13.0"
  required_providers {
    random = { source = "hashicorp/random", version = "~> 3.7" }
  }
}

variable "workloads" {
  type = map(object({
    words     = optional(number, 2)
    separator = optional(string, "-")
    meta      = optional(map(string), {})
  }))
  default = {
    api    = { words = 2, meta = { tier = "web" } }
    worker = { words = 3, separator = "_" }
  }
}

resource "random_pet" "workload" {
  for_each = var.workloads

  length    = each.value.words
  separator = each.value.separator

  lifecycle {
    precondition {
      condition     = each.value.words >= 2 && each.value.words <= 4
      error_message = "Workload ${each.key} must use 2 to 4 words."
    }

    postcondition {
      condition     = length(self.id) > 3
      error_message = "Generated pet name unexpectedly short."
    }
  }
}

check "tier_metadata_present" {
  assert {
    condition     = alltrue([for k, v in var.workloads : try(v.meta["tier"], "") != ""])
    error_message = "One or more workloads omit meta.tier (non-blocking warning)."
  }
}

output "pet_ids" {
  value = { for k, r in random_pet.workload : k => r.id }
}
```

Run `tofu init && tofu apply -auto-approve`. Notice how `random_pet.workload["api"]` and `random_pet.workload["worker"]` are created cleanly, while the `check` block prints a non-blocking warning because `worker` omitted `meta.tier`:

```text
╷
│ Warning: Check block assertion failed
│
│   on main.tf line 44, in check "tier_metadata_present":
│   44:     condition     = alltrue([for k, v in var.workloads : try(v.meta["tier"], "") != ""])
│     ├────────────────
│     │ var.workloads is map of object with 2 elements
│
│ One or more workloads omit meta.tier (non-blocking warning).
╵
```

Clean up with `tofu destroy -auto-approve`.

## Summary

- Use `object(...)` with `optional(type, default)` to define strict, self-documenting module contracts.
- Choose `for_each` over `count` for any resource with identity; migrate existing numeric indices with `moved` blocks.
- Keep `dynamic` blocks for genuinely variable nested schemas, and keep `try()` expressions narrow so typos fail loudly.
- Use `precondition`/`postcondition` for hard correctness invariants and `check` blocks for continuous, non-blocking operational assertions.
