---
title: Mocks and Overrides in tofu test
---

# Mocks and Overrides in tofu test

Running `tofu test` with `command = apply` against live cloud APIs is slow, expensive, and requires network access and credentials. OpenTofu solves this at the test runner level with **provider mocking** (`mock_provider`), **targeted resource/data/module overrides** (`override_resource`, `override_data`, `override_module`), and **state injection** (`state_file`). These primitives let you execute full `apply`-mode dependency graphs, output transformations, and `postcondition` checks completely offline in seconds.

## Mock Providers (`mock_provider`)

A `mock_provider` block intercepts all calls to a provider during `tofu test` and synthesizes computed attributes automatically without contacting any remote API.

- String, number, and boolean computed attributes receive deterministic placeholder values.
- Explicit `mock_resource` and `mock_data` blocks nested inside `mock_provider` let you specify realistic defaults (such as valid ARNs, CIDR blocks, or JSON policies) for attributes that downstream expressions parse.

```hcl
# tests/unit_network.tftest.hcl
mock_provider "aws" {
  mock_resource "aws_vpc" {
    defaults = {
      id         = "vpc-0a1b2c3d4e5f60001"
      arn        = "arn:aws:ec2:us-east-1:123456789012:vpc/vpc-0a1b2c3d4e5f60001"
      cidr_block = "10.20.0.0/16"
    }
  }

  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-east-1a", "us-east-1b", "us-east-1c"]
    }
  }
}

variables {
  name_prefix = "payments"
  vpc_cidr    = "10.20.0.0/16"
}

run "creates_subnets_across_three_azs" {
  command = apply

  assert {
    condition     = length(output.private_subnet_ids) == 3
    error_message = "Expected 3 private subnets matching the mocked AZ count."
  }

  assert {
    condition     = startswith(output.vpc_arn, "arn:aws:ec2:")
    error_message = "VPC ARN should preserve mocked provider format."
  }
}
```

### Mocking Aliased Providers

When a module requires multiple provider configurations (for example, `aws.primary` and `aws.replica`), declare a matching `alias` on `mock_provider` and bind it inside the `run` block or at the file level:

```hcl
mock_provider "aws" {
  alias = "replica"
}

run "cross_region_replication" {
  command = apply

  providers = {
    aws         = aws
    aws.replica = aws.replica
  }

  assert {
    condition     = output.replication_enabled == true
    error_message = "Cross-region replication should be enabled."
  }
}
```

## Targeted Overrides (`override_resource`, `override_data`, `override_module`)

While `mock_provider` replaces an entire provider, `override_*` blocks intercept **individual** resources, data sources, or child module calls—either inside a single `run` block or across the whole `.tftest.hcl` file. Overrides work with both real providers (hybrid testing) and mocked providers (scenario-specific values).

### `override_resource` and `override_data`

Use `override_resource` or `override_data` when one specific resource in a `run` needs different computed values than the provider-wide `mock_provider` defaults:

```hcl
mock_provider "aws" {}

override_data {
  target = data.aws_caller_identity.current
  values = {
    account_id = "111122223333"
    arn        = "arn:aws:iam::111122223333:role/ci-tester"
  }
}

run "builds_account_scoped_policy" {
  command = apply

  override_resource {
    target = aws_kms_key.app
    values = {
      arn    = "arn:aws:kms:us-east-1:111122223333:key/9999-8888"
      key_id = "9999-8888"
    }
  }

  assert {
    condition     = strcontains(output.kms_policy_json, "111122223333")
    error_message = "Policy JSON must embed the overridden account ID."
  }
}
```

### `override_module`

When testing a root or composition module that calls heavy child modules (such as a third-party EKS or VPC module), `override_module` stubs the child module's outputs without executing any of its internal resources:

```hcl
mock_provider "aws" {}

run "app_consumes_stubbed_vpc_module" {
  command = apply

  override_module {
    target = module.vpc
    outputs = {
      vpc_id             = "vpc-stub-01"
      private_subnet_ids = ["subnet-stub-a", "subnet-stub-b"]
    }
  }

  assert {
    condition     = output.service_subnet_count == 2
    error_message = "App module should wire both stubbed private subnets."
  }
}
```

> [!TIP]
> Prefer `override_module` over mocking dozens of low-level resources inside a third-party child module. It keeps unit tests focused on your composition logic rather than third-party module internals.

## Injecting Pre-Existing State with `state_file`

Some module behaviors only trigger on **updates** or **in-place migrations** (for example, `moved` blocks, `create_before_destroy`, or conditional resource retention). The `state_file` attribute on a `run` block loads a fixture `.tfstate` JSON file as the starting state for that run:

```hcl
mock_provider "aws" {}

run "verifies_zero_replacement_after_refactor" {
  command    = plan
  state_file = "tests/fixtures/pre_refactor.tfstate"

  assert {
    condition     = aws_s3_bucket.logs.bucket == "existing-prod-logs"
    error_message = "Refactored bucket must keep its existing name without replacement."
  }
}
```

## Choosing the Right Test Double

| Mechanism | Scope | Replaces Real API Calls? | Primary Use Case |
| :--- | :--- | :--- | :--- |
| **`mock_provider`** | All resources/data for a provider | Yes | Fast offline `command = apply` unit tests |
| **`mock_resource` / `mock_data`** | Resource/data type defaults inside `mock_provider` | Yes | Providing valid ARNs, CIDRs, or JSON formats |
| **`override_resource` / `override_data`** | Single resource or data address | Yes (for that target) | Per-`run` edge cases or hybrid real+stubbed runs |
| **`override_module`** | Entire child module call | Yes (skips child resources) | Isolating root composition from heavy child modules |
| **`state_file`** | Starting state of a `run` block | N/A (state fixture) | Testing upgrades, `moved` blocks, and drift behavior |

## Limitations and Blind Spots

Mocked `tofu test` runs validate HCL logic, types, `for_each` expansion, and output wiring, **not** cloud provider behavior:

- **Provider validation is skipped**: `mock_provider` will not reject an invalid AWS IAM policy JSON, an unsupported instance type, or a conflicting CIDR range.
- **Computed schema blind spots**: If your `postcondition` checks an attribute that the real provider sets dynamically (such as `endpoint` or `status`), you must explicitly populate it in `defaults` or `values`, or the mock will synthesize an arbitrary placeholder string.
- **Keep integration tests**: Pair mocked unit tests with at least one real `command = apply` smoke test in a sandbox account before releasing breaking module changes.
