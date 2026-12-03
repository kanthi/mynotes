---
title: 'Telling Plan What Apply Will Know: convert and the assume Functions'
---

# Telling Plan What Apply Will Know: convert and the assume Functions

During `tofu plan`, OpenTofu evaluates expressions against a mix of known configuration values and **unknown** attributes that cloud APIs will only return during `tofu apply`. When an unknown value enters a conditional, a `jsondecode()` call, or a `for_each` map, the type and structure of downstream expressions often collapse into an opaque `(known after apply)` placeholder—or fail planning outright with `Invalid for_each argument`.

OpenTofu 1.13 addresses this at the language level with `convert` and the `assume` function family. Both give the planner explicit structural or semantic guarantees about values whose runtime content is not yet known, while enforcing those guarantees at apply time if the remote API violates them.

## Why Unknown Values Cascade During Plan

OpenTofu's expression engine (`cty`) tracks two distinct properties for every value:

- **Type**: What shape the value has (`string`, `list(string)`, `object({ id = string })`, or the dynamic pseudo-type `any`).
- **Knownness**: Whether the concrete value is known at plan time or marked `(known after apply)`.

A value can be **unknown with a concrete type** (for example, `aws_vpc.main.id` is an unknown `string`) or **unknown with a dynamic type** (for example, `jsondecode(aws_secretsmanager_secret_version.app.secret_string)` has type `any` because the JSON schema cannot be inferred from an unknown string).

Dynamic unknowns are contagious:

1. Accessing `.endpoint` on a dynamically typed unknown fails or yields another dynamic unknown.
2. Passing an unknown into `for_each` fails planning whenever OpenTofu cannot determine the map keys or set elements before apply.
3. Comparing an unknown string with `!= null` or `startswith(..., "vpc-")` returns an unknown boolean, which forces ternary expressions (`cond ? a : b`) to evaluate both branches and often lose type precision.

## Explicit Schema Enforcement with convert

The `convert(value, type)` function forces `value` to conform to an explicit HCL type constraint—using the exact same type syntax as `variable` blocks—and returns a value of that concrete type.

```hcl
convert(value, type_constraint)
```

Shorthand functions such as `tostring(v)`, `tonumber(v)`, `tobool(v)`, `tolist(v)`, `toset(v)`, and `tomap(v)` are special cases of `convert` with fixed target types. `convert` generalizes this to nested `object(...)`, `tuple(...)`, `list(...)`, `map(...)`, and `optional(...)` constraints.

### Normalizing Dynamic Decoder Output

Functions like `jsondecode()` and `yamldecode()` return values whose type depends on the input text. When the input comes from a resource attribute that is unknown during initial creation, `jsondecode()` produces a dynamically typed unknown. Wrapping it in `convert()` restores the schema at plan time:

```hcl
locals {
  raw_config = aws_ssm_parameter.service_config.value

  # Without convert(), service_config has an unknown dynamic type at plan time.
  # With convert(), downstream references know the exact attribute types and defaults.
  service_config = convert(
    jsondecode(local.raw_config),
    object({
      endpoint = string
      port     = optional(number, 443)
      features = optional(map(bool), {})
    })
  )
}

resource "aws_ssm_parameter" "derived_port" {
  name  = "/app/derived-port"
  type  = "String"
  value = tostring(local.service_config.port)
}
```

Even when `aws_ssm_parameter.service_config.value` is `(known after apply)`, OpenTofu knows during `tofu plan` that `local.service_config` is an object with `endpoint` (`string`), `port` (`number`), and `features` (`map(bool)`).

### Enforcing Module and Variable Contracts Inline

When transforming data inside `locals` or module `output` blocks, `convert()` validates structural conformance without requiring an intermediate `variable` block:

```hcl
locals {
  endpoints = [
    for item in var.raw_endpoints : convert(item, object({
      name = string
      cidr = string
      tls  = optional(bool, true)
    }))
  ]
}
```

> [!TIP]
> Pair `convert()` with `optional(type, default)` to backfill missing keys from heterogeneous YAML or JSON files in a single pass, eliminating scattered `lookup()` and `try()` calls across downstream resources.

## Refining Unknown Values with the assume Functions

While `convert()` locks down a value's **type**, the `assume` functions attach **value-level invariants** to expressions that are `(known after apply)`. They tell the planner what properties the runtime value is guaranteed to satisfy so conditional logic and validations can resolve during `tofu plan`.

### assumenotnull

Many provider attributes are typed as nullable strings or objects even when a given configuration always produces a non-null result. Checking `val != null` on an unknown value normally yields an unknown boolean. Wrapping the expression in `assumenotnull(value)` informs the planner that the result will never be `null`:

```hcl
locals {
  vpc_id = assumenotnull(aws_vpc.main.id)
}

output "vpc_is_present" {
  # Evaluates to true at plan time instead of (known after apply)
  value = local.vpc_id != null
}
```

If `aws_vpc.main.id` unexpectedly evaluates to `null` during `tofu apply`, OpenTofu aborts the apply with an assumption-violation error rather than allowing invalid data to propagate.

### assumestringprefix

When resource IDs or ARNs follow a deterministic prefix, downstream `startswith()` checks or prefix-based routing normally block on unknown values. `assumestringprefix(value, prefix)` asserts that the unknown string will begin with `prefix`:

```hcl
locals {
  subnet_id = assumenotnull(
    assumestringprefix(aws_subnet.private.id, "subnet-")
  )
}

resource "aws_ssm_parameter" "subnet_prefix_check" {
  name  = "/network/subnet-valid"
  type  = "String"
  # Evaluates to "true" during plan
  value = tostring(startswith(local.subnet_id, "subnet-"))
}
```

Composability is intentional: `assumenotnull(assumestringprefix(...))` stacks both guarantees onto the same unknown expression.

### Combining convert and assume in Module Boundaries

In multi-module architectures, root modules frequently pass a newly created resource's JSON or object output into a child module whose `variable` validation or `lifecycle` preconditions inspect fields of that output:

```hcl
module "cluster" {
  source = "./modules/eks"
  # ...
}

locals {
  cluster_meta = convert(
    assumenotnull(module.cluster.metadata_json_decoded),
    object({
      oidc_issuer = string
      endpoint    = string
    })
  )
}

module "irsa" {
  source      = "./modules/irsa"
  oidc_issuer = assumestringprefix(local.cluster_meta.oidc_issuer, "https://")
}
```

Here, `modules/irsa` can run plan-time `validation` checks such as `startswith(var.oidc_issuer, "https://")` without failing or deferring to apply time, even on a greenfield deployment where `module.cluster` has not yet been created.

## Plan-Time vs Apply-Time Semantics

| Mechanism | Evaluated at `plan` | Enforced at `apply` | What happens on mismatch |
| :--- | :--- | :--- | :--- |
| `convert(v, type)` | Checks static type compatibility; projects target type onto unknown | Converts concrete runtime value to `type` | Apply fails if runtime value cannot coerce to `type` |
| `assumenotnull(v)` | Marks unknown value as guaranteed non-null | Verifies runtime value is not `null` | Apply fails with an assumption violation error |
| `assumestringprefix(v, p)` | Records prefix constraint on unknown string | Verifies runtime string starts with `p` | Apply fails with an assumption violation error |

> [!CAUTION]
> Never use `assume` functions to silence a genuine uncertainty. If a cloud API legitimately returns `null` when a feature flag is disabled (for example, `load_balancer_ip` on an internal service), wrapping it in `assumenotnull()` turns a valid `null` state into a guaranteed `tofu apply` failure.

## Failure Modes and Debugging

### Over-Constraining Nullable Attributes

Wrapping an optional attribute in `assumenotnull()` when a provider returns `null` under certain resource arguments causes `tofu plan` to succeed cleanly while `tofu apply` fails midway through the graph, potentially leaving upstream resources already created. Always verify provider schema behavior (for example, whether an attribute is computed-only vs conditionally populated) before asserting non-nullability.

### Masking Errors with try()

Avoid wrapping `convert()` inside `try()` when parsing external configuration files:

```hcl
# Anti-pattern: silently swallows schema typos in config.yaml
locals {
  bad = try(convert(yamldecode(file("config.yaml")), object({ port = number })), { port = 8080 })
}
```

If `config.yaml` contains `port = "eighty"`, `try()` catches the conversion error and silently falls back to `8080`. Let `convert()` fail loudly so schema violations surface immediately during `tofu validate` or `tofu plan`.

### Expecting assume to Fix Dynamic for_each Keys

`assume` functions refine value properties (non-nullness, string prefixes), not the cardinality or key set of an unknown map. If `aws_subnet.private[*].id` has an unknown length because `count` depends on a data source not yet read, `assumenotnull()` cannot make those IDs valid `for_each` keys. For `for_each` stability, derive map keys from static configuration identifiers (such as `"az-a"`, `"az-b"`) rather than provider-generated IDs—a pattern covered further in [Type System Depth, Dynamic Blocks, and Continuous Checks](05b-type-system-dynamic-and-check-blocks.md) and [Variables, Locals, and Outputs](05-variables-locals-outputs.md).
