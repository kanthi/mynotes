---
title: Provisioners and Importing Existing Infrastructure
---

# Provisioners and Importing Existing Infrastructure

OpenTofu is built around declarative state reconciliation, yet two real-world boundaries force you to cross between imperative scripts and existing manual infrastructure: **provisioners** (executing commands during resource creation or destruction) and **imports** (bringing pre-existing cloud resources under OpenTofu state management). Using provisioners carelessly breaks plan determinism, while declarative `import` blocks turn brownfield adoption into a reviewable, repeatable Git workflow.

## Provisioners: Mechanics and Why They Are a Last Resort

Provisioners (`local-exec`, `remote-exec`, and `file`) run scripts on the OpenTofu runner or over SSH/WinRM on a newly created or about-to-be-destroyed resource. Unlike provider resources, provisioners have **no state schema, no drift detection, and no diff preview**—`tofu plan` cannot predict what an arbitrary shell script will change.

```hcl
resource "aws_instance" "legacy_worker" {
  ami           = var.ami_id
  instance_type = "t4g.medium"

  provisioner "local-exec" {
    command = "echo ${self.private_ip} >> ${path.module}/inventory.txt"
  }
}
```

### Creation-Time vs. Destroy-Time Provisioners

- **Creation-time (default)**: Runs once after the resource is created. If a creation-time provisioner exits non-zero (and `on_failure` is not set to `continue`), OpenTofu marks the resource as **tainted** in state. On the next `tofu apply`, OpenTofu destroys and recreates the entire resource, even if the cloud object itself was healthy.
- **Destroy-time (`when = destroy`)**: Runs before the resource is destroyed. Destroy-time provisioners are notoriously fragile: they can only reference `self`, `count.index`, and `each.key`—referencing external resources, variables, or locals inside a `when = destroy` block is forbidden because those values may no longer exist during destruction.

```hcl
resource "aws_instance" "agent" {
  ami           = var.ami_id
  instance_type = "t4g.small"

  provisioner "local-exec" {
    when       = destroy
    command    = "curl -fsS -X DELETE https://registry.internal/nodes/${self.id}"
    on_failure = continue
  }
}
```

> [!WARNING]
> If a `when = destroy` provisioner uses the default `on_failure = fail` and the remote endpoint is unreachable or already decommissioned, `tofu destroy` becomes permanently wedged until you manually edit state or remove the provisioner.

### Modern Alternatives to Provisioners

Before reaching for `local-exec` or `remote-exec`, use one of these deterministic alternatives:

| Task | Provisioner Anti-Pattern | Preferred Production Alternative |
| --- | --- | --- |
| VM package/config bootstrap | `remote-exec` running `apt`/`ansible` over SSH | Golden images (Packer) + `cloud-init` (`user_data`) |
| Kubernetes / Helm / API calls | `local-exec` invoking `kubectl` or `curl` | Dedicated providers (`kubernetes`, `helm`, `http`, `restapi`) |
| Asset builds or hash triggers | `local-exec` with `null_resource` | Built-in `terraform_data` resource or CI pipeline build step |
| Post-destroy cleanup | `when = destroy` `local-exec` | Cloud-native lifecycle hooks, EventBridge/Lambda, or `removed` |

When you genuinely need a local trigger tied to configuration changes without creating a cloud object, prefer the built-in `terraform_data` resource (no external `null` provider required) paired with `triggers_replace`:

```hcl
resource "terraform_data" "smoke_test" {
  triggers_replace = [
    aws_lb.api.dns_name,
    var.release_sha,
  ]

  provisioner "local-exec" {
    command = "curl -fsS --retry 5 https://${aws_lb.api.dns_name}/healthz"
  }
}
```

## Importing Existing Infrastructure

Adopting brownfield infrastructure—resources created via cloud consoles, CLI scripts, or another IaC tool—requires mapping each live cloud object's provider ID to a `resource` block in OpenTofu state.

### Declarative `import` Blocks vs. `tofu import` CLI

The legacy `tofu import <address> <id>` command mutates the remote state file immediately from a local workstation, leaves no audit trail in Git, and cannot be previewed in a pull request. Declarative `import` blocks solve all three problems by making imports part of the standard `tofu plan` / `tofu apply` lifecycle:

```hcl
# imports.tf
import {
  to = aws_s3_bucket.audit_logs
  id = "acme-prod-audit-logs"
}

resource "aws_s3_bucket" "audit_logs" {
  bucket = "acme-prod-audit-logs"
}
```

Running `tofu plan` shows:

```text
  # aws_s3_bucket.audit_logs will be imported
    resource "aws_s3_bucket" "audit_logs" {
        bucket = "acme-prod-audit-logs"
        id     = "acme-prod-audit-logs"
        ...
    }

Plan: 1 to import, 0 to add, 0 to change, 0 to destroy.
```

> [!IMPORTANT]
> Always inspect the plan diff carefully before running `tofu apply` on an `import` block. An `import` block can both import the resource *and* modify or even replace it in the same apply if your HCL arguments do not match the live cloud configuration. Aim for `0 to change, 0 to destroy` on the initial import commit, then make intentional attribute updates in a subsequent PR.

### Generating HCL Automatically with `-generate-config-out`

When importing complex existing resources (such as IAM policies, security groups, or RDS instances with dozens of attributes), write the `import` block first and let OpenTofu generate the initial `resource` block:

```bash
tofu plan -generate-config-out=generated_resources.tf
```

Review `generated_resources.tf` before committing: generated configurations often include read-only or mutually exclusive attributes (for example, both `availability_zone` and `subnet_id`, or default `null` fields) that should be cleaned up and parameterized with variables or locals.

### Bulk Imports with `for_each` (OpenTofu 1.7+)

OpenTofu 1.7 added `for_each` support inside `import` blocks, allowing you to import an entire map of existing resources—including resources inside `for_each` modules—without writing one `import` block per item:

```hcl
locals {
  existing_queues = {
    orders   = "https://sqs.us-east-1.amazonaws.com/123456789012/orders"
    payments = "https://sqs.us-east-1.amazonaws.com/123456789012/payments"
    emails   = "https://sqs.us-east-1.amazonaws.com/123456789012/emails"
  }
}

import {
  for_each = local.existing_queues
  to       = aws_sqs_queue.work[each.key]
  id       = each.value
}

resource "aws_sqs_queue" "work" {
  for_each = local.existing_queues
  name     = each.key
}
```

You can also target a resource inside a child module directly:

```hcl
import {
  to = module.network.aws_vpc.this
  id = "vpc-0a1b2c3d4e5f67890"
}
```

### Importing with `identity` vs. String `id`

Most providers accept a string `id` (such as an ARN, bucket name, or composite `vpc-id:cidr` string—check the **Import** section of each resource's provider documentation). Note that `import` blocks are idempotent once applied: if the resource at `to` is already in state, OpenTofu treats the `import` block as a no-op, though keeping your repository clean by removing applied `import` blocks in a follow-up commit is good hygiene.

## Failure Modes and Operational Safeguards

1. **Tainted resources after transient provisioner failures**: A flaky network call in `local-exec` or SSH timeout in `remote-exec` taints a healthy VM, forcing a destructive replacement on the next apply. Move runtime configuration into `cloud-init` or configuration management agents instead of SSH provisioners.
2. **Importing with mismatched force-new attributes**: Importing an `aws_instance` or `aws_db_instance` with a slightly different `availability_zone`, `vpc_security_group_ids`, or `kms_key_id` than the live resource will schedule an immediate replacement (`1 to import, 1 to add, 1 to destroy`). Always verify `0 to destroy` in `tofu plan`.
3. **Importing into the wrong provider instance**: When using multi-region or `for_each` providers (see [Provider Instances with for_each and the enabled Meta-Argument](09a-provider-instances-and-enabled.md)), ensure the target `resource` block specifies the matching `provider = ...` attribute; otherwise `tofu plan` searches the default region and reports that the resource ID does not exist.
4. **Hardcoded secrets in `remote-exec` or `connection` blocks**: Never embed SSH private keys or passwords in `.tf` files. Use short-lived ephemeral credentials, SSH agent forwarding in controlled runners, or SSM Session Manager / cloud-native run-command mechanisms instead of open port 22.
