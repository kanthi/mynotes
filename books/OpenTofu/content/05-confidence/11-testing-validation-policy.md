---
title: Testing, Validation, Formatting, and Policy Enforcement
---

# Testing, Validation, Formatting, and Policy Enforcement

Shipping infrastructure changes without automated verification turns production into the test environment. Because cloud APIs are slow, stateful, and billed per resource-hour, effective OpenTofu verification uses a layered pyramid: fast, free static checks run on every keystroke and pull request, mocked unit tests validate module logic without cloud credentials, policy-as-code gates inspect the serialized plan before apply, and ephemeral integration tests verify real provider behavior in isolated sandboxes.

![OpenTofu validation, testing, and policy pyramid from static fmt and validate to mocked tofu test unit runs, OPA/Conftest plan checks, and ephemeral apply tests.](../../images/diagram-opentofu-testing-pyramid.svg)

## Layer 1: Formatting and Static Validation

Static checks catch syntax errors, type mismatches, and style drift in milliseconds with zero network or cloud calls.

### Formatting (`tofu fmt`)

`tofu fmt` enforces canonical HCL style (two-space indentation, aligned `=` signs, consistent block spacing). Run it in check mode inside pre-commit hooks and CI so unformatted code fails fast:

```bash
# Rewrite files locally
tofu fmt -recursive

# Enforce formatting in CI (exits non-zero if any file differs)
tofu fmt -check -diff -recursive
```

### Schema and Expression Validation (`tofu validate`)

`tofu validate` initializes provider schemas (without backend state access) and checks argument names, type constraints, variable references, and expression validity:

```bash
tofu init -backend=false
tofu validate
```

For machine-readable CI annotations, pass `-json`:

```bash
tofu validate -json | jq '{valid, error_count, warning_count}'
```

### Static Linters and Security Scanners

`tofu validate` only checks what OpenTofu core and provider schemas enforce; it does not catch cloud-specific anti-patterns (such as invalid AWS instance types, unused variables, or overly permissive security groups). Pair it with:

- **TFLint**: Provider-aware linting for deprecated syntax, invalid instance/SKU names, and naming conventions.
- **Trivy** (or **Checkov**): Static misconfiguration scanning for unencrypted storage, public S3 buckets, and wildcard IAM policies.

```bash
# Provider-aware linting
tflint --init
tflint --recursive

# Static security & misconfiguration scan
trivy config --severity HIGH,CRITICAL --exit-code 1 .
```

## Layer 2: Input Validation, Preconditions, Postconditions, and `check` Blocks

Embedding invariants directly in HCL ensures contracts are enforced during `tofu plan` and `tofu apply`, not only in external CI scripts.

- **`variable` `validation` blocks**: Reject invalid caller inputs before planning begins.
- **`lifecycle` `precondition` / `postcondition`**: Assert assumptions on dependencies and created attributes; a failed `postcondition` halts the apply before downstream resources consume bad outputs.
- **`check` blocks**: Continuous assertions (evaluated during `plan` and `apply`) that emit warnings without aborting execution—ideal for verifying live HTTP health endpoints or certificate expiration dates (see [Type System, Dynamic, and Check Blocks](../02-language/05b-type-system-dynamic-and-check-blocks.md)).

```hcl
variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, or prod."
  }
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "org-artifacts-${var.environment}"

  lifecycle {
    postcondition {
      condition     = startswith(self.arn, "arn:aws:s3:::")
      error_message = "Bucket ARN must be a valid AWS S3 ARN."
    }
  }
}
```

## Layer 3: Native Testing with `tofu test`

OpenTofu's built-in test runner (`tofu test`) executes `.tftest.hcl` files against your module using either `command = plan` (fast dry-run assertions) or `command = apply` (real or mocked resource creation).

```hcl
# tests/storage.tftest.hcl
variables {
  environment = "prod"
}

run "plan_enforces_prod_naming" {
  command = plan

  assert {
    condition     = aws_s3_bucket.artifacts.bucket == "org-artifacts-prod"
    error_message = "Expected prod bucket name to include environment suffix."
  }
}

run "rejects_invalid_environment" {
  command = plan

  variables {
    environment = "qa"
  }

  expect_failures = [
    var.environment,
  ]
}
```

`expect_failures` turns negative test cases (verifying that invalid inputs, preconditions, or `check` blocks fail as designed) into passing tests. For unit testing without cloud credentials using `mock_provider` and `override_*` blocks, see [Mocks and Overrides in tofu test](11b-mocks-and-overrides-in-tofu-test.md).

## Layer 4: Policy-as-Code on Plan Artifacts (OPA and Conftest)

Static HCL scanners cannot evaluate computed values resolved during planning (for example, `for_each` maps, module outputs, or `locals` combining variables). Evaluating the JSON plan (`tofu show -json tfplan`) with Open Policy Agent (OPA) / Conftest enforces organizational guardrails on the exact infrastructure diff before apply.

```bash
tofu plan -out=tfplan.binary
tofu show -json tfplan.binary > tfplan.json
conftest test tfplan.json --policy policy/
```

Write Rego policies in `policy/security.rego` to block unapproved resource changes, missing tags, or public exposure:

```rego
package main

import rego.v1

required_tags := {"owner", "environment", "cost_center"}

deny contains msg if {
	some rc in input.resource_changes
	rc.change.actions[_] in {"create", "update"}
	tags := object.get(rc.change.after, "tags", {})
	missing := required_tags - object.keys(tags)
	count(missing) > 0
	msg := sprintf("%s is missing required tags: %v", [rc.address, missing])
}

deny contains msg if {
	some rc in input.resource_changes
	rc.type == "aws_security_group_rule"
	rc.change.actions[_] in {"create", "update"}
	rc.change.after.type == "ingress"
	"0.0.0.0/0" in rc.change.after.cidr_blocks
	rc.change.after.from_port == 22
	msg := sprintf("%s allows SSH (port 22) from 0.0.0.0/0", [rc.address])
}
```

> [!IMPORTANT]
> Always run policy checks against `tofu show -json tfplan.binary` rather than raw `.tf` files alone. Only the plan JSON resolves dynamic expressions, `for_each` keys, and module composition into the concrete `resource_changes` array.

## Layer 5: Ephemeral Integration Tests

Mocked `tofu test` runs cannot catch provider API quirks, IAM permission gaps, or resource quota limits. Reserve `command = apply` integration tests (or Go-based Terratest suites) for shared modules and critical paths:

- Run in a dedicated sandbox account with short-lived OIDC credentials.
- Namespace all test resources with a random suffix (`random_id`) so parallel CI runs never collide.
- Rely on `tofu test` automatic teardown—or a scheduled cloud-nuke/janitor job—to clean up orphaned resources if a test runner crashes mid-apply.

## Recommended CI Pipeline Order

| Stage | Command | Speed | Credentials Required | Blocking Gate |
| :--- | :--- | :--- | :--- | :--- |
| **1. Format & Lint** | `tofu fmt -check -recursive && tflint --recursive` | < 5s | None | Yes |
| **2. Validate & Scan** | `tofu validate && trivy config .` | < 10s | None | Yes |
| **3. Unit Tests** | `tofu test -filter=tests/unit_*.tftest.hcl` | < 15s | None (mocked) | Yes |
| **4. Plan & Policy** | `tofu plan -out=tfplan && tofu show -json tfplan \| conftest test -` | 15–60s | Read-only / Plan | Yes |
| **5. Integration** | `tofu test -filter=tests/int_*.tftest.hcl` | 2–15m | Sandbox Apply | On module release / merge |
