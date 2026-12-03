---
title: HCL Syntax and Language Fundamentals
---

# HCL Syntax and Language Fundamentals

HashiCorp Configuration Language (HCL2) is a structured configuration language designed to balance human readability with machine-analyzable dependency graphs. Unlike YAML or JSON, HCL2 natively embeds an expression engine, type system, and string templating without requiring external preprocessors.

## Blocks, Arguments, and Comments

Every `.tofu` or `.tf` file consists of **blocks** and **arguments**:

```hcl
# Single-line comment (preferred by `tofu fmt`)
// Also a valid single-line comment
/*
  Multi-line block comment
*/

resource "aws_s3_bucket" "artifacts" {
  bucket = "acme-build-artifacts-prod"

  tags = {
    Environment = "prod"
    ManagedBy   = "opentofu"
  }
}
```

- **Block**: `block_type "label_1" "label_2" { ... }`. The number of labels depends on the block type (`resource` takes two labels: resource type and local name; `variable` takes one; `locals` takes zero).
- **Argument**: `identifier = expression`. Within a block, arguments are declarative—order does not matter, and `tofu fmt` normalizes alignment and spacing.

> [!TIP]
> Run `tofu fmt -recursive` before committing and `tofu fmt -check -recursive` in CI pull-request checks. Consistent formatting eliminates noisy whitespace diffs during code review.

### JSON Configuration Syntax (`.tofu.json` / `.tf.json`)

When generating OpenTofu configuration programmatically from Python, Go, or Nix, emit `.tofu.json` or `.tf.json` instead of templating HCL strings. Every HCL block maps to a nested JSON object keyed by block type and labels:

```json
{
  "resource": {
    "aws_s3_bucket": {
      "artifacts": {
        "bucket": "acme-build-artifacts-prod",
        "tags": {
          "Environment": "prod",
          "ManagedBy": "opentofu"
        }
      }
    }
  }
}
```

## Types and Expressions

HCL2 distinguishes between primitive, collection, and structural types:

| Category | Types | Example |
| :--- | :--- | :--- |
| **Primitive** | `string`, `number`, `bool` | `"us-east-1"`, `443`, `true` |
| **Collection** | `list(T)`, `set(T)`, `map(T)` | `["a", "b"]`, `toset(["a", "b"])`, `{ env = "prod" }` |
| **Structural** | `object({...})`, `tuple([...])` | `{ name = string, port = number }`, `["prod", 8080]` |
| **Special** | `null`, `any` | `null` (omits optional argument) |

### String Templates, Heredocs, and Directives

Strings support `${...}` interpolation, indented heredocs (`<<-EOF` strips common leading whitespace), and template directives (`%{if ...}`, `%{for ...}`):

```hcl
locals {
  ports = [80, 443]

  nginx_upstream = <<-EOF
    upstream app_backend {
    %{for p in local.ports~}
      server 127.0.0.1:${p};
    %{endfor~}
    }
  EOF
}
```

The `~` inside `%{for ...~}` and `%{endfor~}` trims trailing newlines and whitespace so generated configs stay clean.

### `for` Expressions, Splats, and Conditionals

Use `for` expressions to transform lists and maps without imperative loops:

```hcl
variable "subnets" {
  type = map(object({
    cidr = string
    az   = string
    pub  = bool
  }))
  default = {
    app_a = { cidr = "10.0.1.0/24", az = "us-east-1a", pub = false }
    app_b = { cidr = "10.0.2.0/24", az = "us-east-1b", pub = false }
    web_a = { cidr = "10.0.10.0/24", az = "us-east-1a", pub = true }
  }
}

locals {
  # Filter to private subnets and project CIDR list
  private_cidrs = [
    for name, cfg in var.subnets : cfg.cidr
    if !cfg.pub
  ]

  # Group subnet names by availability zone using `...`
  subnets_by_az = {
    for name, cfg in var.subnets : cfg.az => name...
  }

  # Ternary conditional expression
  nat_count = length(local.private_cidrs) > 0 ? 1 : 0
}
```

Splat expressions (`[*]`) extract an attribute from every element in a list: `aws_subnet.private[*].id`.

## Built-in Functions and `tofu console`

OpenTofu includes over 100 built-in functions (user-defined HCL functions are not supported; complex logic belongs in provider functions or modules). Test expressions interactively with `tofu console`:

```bash
tofu console
> cidrsubnet("10.0.0.0/16", 8, 2)
"10.0.2.0/24"
> coalesce(null, "", "fallback")
"fallback"
> try(tonumber("not-a-number"), 0)
0
```

Commonly used production functions include:
- **Collections**: `merge()`, `concat()`, `flatten()`, `distinct()`, `lookup()`
- **Encoding & Files**: `jsonencode()`, `yamlencode()`, `file()`, `templatefile()`
- **Error Handling**: `try()` (evaluates arguments left-to-right, returning the first without error) and `can()` (returns `bool` for validation rules)

For type conversion and runtime type assertions, see [Convert and Assume Functions](05a-convert-and-assume-functions.md).

## Meta-Arguments

Meta-arguments apply across any `resource` (and most `data` or `module`) blocks to control multiplicity, ordering, and lifecycle behavior:

| Meta-Argument | Purpose | Example |
| :--- | :--- | :--- |
| `for_each` | Creates one instance per map key or set element | `for_each = var.subnets` |
| `count` | Creates `N` indexed instances (`0..N-1`) | `count = var.enable_waf ? 1 : 0` |
| `depends_on` | Adds an explicit DAG edge | `depends_on = [aws_iam_role_policy.read]` |
| `provider` | Selects an aliased provider configuration | `provider = aws.west` |
| `lifecycle` | Controls replace order, protection, and drift rules | `prevent_destroy = true` |

```hcl
resource "aws_db_instance" "primary" {
  identifier     = "orders-prod"
  engine         = "postgres"
  instance_class = "db.r6g.large"

  lifecycle {
    prevent_destroy       = true
    create_before_destroy = true
    ignore_changes        = [engine_version]
  }
}
```

## Common Language Failure Modes

1. **`count` Index-Shift Destruction**: Using `count = length(var.users)` with `["alice", "bob", "carol"]` binds `alice` to `[0]`, `bob` to `[1]`, and `carol` to `[2]`. Removing `"alice"` shifts `bob` to `[0]` and `carol` to `[1]`, causing OpenTofu to destroy and recreate `bob` and `carol`. **Always use `for_each` with stable string keys** for collections of distinct resources, reserving `count` strictly for `0` or `1` feature toggles.
2. **Unknown `for_each` Keys at Plan Time**: `for_each` keys must be known during `tofu plan`. Passing an attribute computed only during `tofu apply` (such as a newly created resource's generated IDs) fails with `Invalid for_each argument`. Key the `for_each` map on static identifiers known before `apply`.
3. **Overbroad `try()` Masking Bugs**: Wrapping a large expression in `try(..., null)` silently swallows typos and schema mismatches, returning `null` instead of failing fast. Restrict `try()` to small, expected optional lookups.
4. **Abusing `ignore_changes = all`**: Silencing all drift prevents OpenTofu from managing the resource's configuration while still keeping it in state. Limit `ignore_changes` to specific attributes mutated externally (such as `desired_count` on an autoscaled ECS service).

Continue to [Variables, Locals, and Outputs](05-variables-locals-outputs.md) for dataflow and precedence rules, and [Type System, Dynamic Blocks, and Check Blocks](05b-type-system-dynamic-and-check-blocks.md) for advanced schema validation.
