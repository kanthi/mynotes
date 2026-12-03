---
title: Workspaces, Lifecycle Rules, and Dependencies
---

# Workspaces, Lifecycle Rules, and Dependencies

Managing infrastructure safely over time requires controlling three distinct dimensions: **where state is isolated** (workspaces vs. separate root directories), **how individual resources transition between states** (`lifecycle` rules), and **in what order OpenTofu traverses the graph** (implicit and explicit dependencies). Misconfiguring any of the three leads to cross-environment contamination, unexpected downtime during replacements, or cascading graph rebuilds.

![OpenTofu resource replacement lifecycle comparing default destroy-then-create against create_before_destroy and showing prevent_destroy and ignore_changes guards.](../../images/diagram-opentofu-lifecycle-graph.svg)

## Workspaces vs. Directory/Backend Isolation

Every OpenTofu backend starts with a single `default` workspace. Running `tofu workspace new <name>` creates an additional named state file within the *same* backend configuration and exposes the active name via `terraform.workspace`.

```bash
tofu workspace list
tofu workspace new ephemeral-pr-412
tofu workspace select ephemeral-pr-412
tofu apply -var="branch=pr-412"
```

Inside HCL, configurations typically branch on `terraform.workspace` for naming or sizing:

```hcl
locals {
  is_prod = terraform.workspace == "prod"
  db_size = local.is_prod ? "db.r7g.large" : "db.t4g.small"
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "acme-artifacts-${terraform.workspace}"
}
```

### Why Workspaces Fail for Long-Lived Environments

Workspaces share the **exact same backend credentials, OpenTofu version, provider versions, and HCL code**. That coupling creates severe operational risks when used to separate `dev`, `staging`, and `prod`:

| Criterion | Named Workspaces (`tofu workspace`) | Separate Root Directories / Stacks |
| --- | --- | --- |
| State isolation | Separate state keys in one backend bucket | Completely separate backends, accounts, and KMS keys |
| IAM blast radius | Same backend role can read/write all workspaces | Least-privilege IAM role per environment |
| Code & provider promotion | All workspaces run identical HCL simultaneously | Promote pinned module/provider versions `dev -> staging -> prod` |
| Ideal use case | Ephemeral PR previews, feature branches, identical sandboxes | Long-lived environments (`dev`, `staging`, `prod`), multi-account |

> [!WARNING]
> Never rely solely on `if terraform.workspace == "prod"` conditionals to protect production. A developer who forgets to run `tofu workspace select dev` before `tofu destroy` can wipe production using valid credentials. Use separate root directories with distinct backend state keys and IAM roles for production environments.

## Controlling Resource Transitions with `lifecycle`

By default, when an immutable attribute changes (such as an AMI ID on an EC2 instance or a `name_prefix` change on a launch template), OpenTofu **destroys the existing resource first, then creates the replacement**. For stateless or zero-downtime components, that default causes an outage window. The `lifecycle` meta-argument overrides this behavior per resource.

### `create_before_destroy`

Setting `create_before_destroy = true` reverses the replacement order: OpenTofu provisions the replacement resource, updates downstream references to point to it, and only then destroys the old resource.

```hcl
resource "aws_launch_template" "app" {
  name_prefix   = "app-node-"
  image_id      = var.ami_id
  instance_type = "t4g.medium"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_autoscaling_group" "app" {
  name_prefix         = "app-asg-"
  vpc_zone_identifier = var.subnet_ids
  min_size            = 2
  max_size            = 6

  launch_template {
    id      = aws_launch_template.app.id
    version = "$Latest"
  }

  lifecycle {
    create_before_destroy = true
  }
}
```

Two rules govern `create_before_destroy`:

1. **Avoid fixed unique names**: If a resource specifies a static `name = "app-sg"` instead of `name_prefix = "app-sg-"`, the cloud API will reject creating the replacement because the old resource still holds that name.
2. **Propagation to dependencies**: OpenTofu automatically propagates `create_before_destroy` *upward* to any resource that the `create_before_destroy` resource depends on. You cannot create the new child before the old child is destroyed unless its new parent is also created before the old parent is destroyed.

### `prevent_destroy`

`prevent_destroy = true` causes `tofu plan` and `tofu apply` to abort with an error if any change would destroy the resource—whether from `tofu destroy`, removing the `resource` block, or modifying a force-replacement attribute.

```hcl
resource "aws_db_instance" "primary" {
  identifier     = "orders-prod"
  engine         = "postgres"
  instance_class = "db.r7g.large"

  lifecycle {
    prevent_destroy = true
  }
}
```

> [!NOTE]
> `prevent_destroy` only protects a resource while its `resource` block exists in the configuration. If someone deletes the entire `resource` block from `.tf` files, `prevent_destroy` is gone too unless the state entry is guarded by IAM permissions, cloud deletion protection (`deletion_protection = true`), or a `removed` check in CI.

### `ignore_changes`

External controllers—such as Kubernetes Horizontal Pod Autoscalers, AWS Auto Scaling, or security scanners adding compliance tags—often mutate attributes after creation. `ignore_changes` tells OpenTofu to ignore diffs on specific attributes after initial creation:

```hcl
resource "aws_ecs_service" "api" {
  name            = "checkout-api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = 3

  lifecycle {
    ignore_changes = [
      desired_count,
      tags["LastScannedAt"],
    ]
  }
}
```

Avoid `ignore_changes = all` except when adopting legacy resources temporarily. Ignoring all attributes turns OpenTofu into a create-only tool that silently hides configuration drift.

### `replace_triggered_by`

When a resource must be replaced whenever another resource or attribute changes—even if its own arguments did not change—use `replace_triggered_by`:

```hcl
resource "terraform_data" "config_version" {
  input = sha256(file("${path.module}/config/nginx.conf"))
}

resource "aws_instance" "proxy" {
  ami           = var.ami_id
  instance_type = "t4g.small"

  lifecycle {
    replace_triggered_by = [
      terraform_data.config_version.output
    ]
  }
}
```

`replace_triggered_by` accepts references to managed resources, resource instances, or specific attributes of managed resources (not variables or locals directly; wrap those in `terraform_data` as shown above).

### `precondition` and `postcondition`

Embed domain invariants directly inside `lifecycle` blocks to fail fast with actionable messages instead of cryptic cloud API errors:

```hcl
resource "aws_subnet" "private" {
  vpc_id            = var.vpc_id
  cidr_block        = var.subnet_cidr
  availability_zone = var.az

  lifecycle {
    precondition {
      condition     = cidrsubnet(var.vpc_cidr, 0, 0) != "" && can(cidrnetmask(var.subnet_cidr))
      error_message = "subnet_cidr must be a valid IPv4 CIDR block."
    }

    postcondition {
      condition     = self.map_public_ip_on_launch == false
      error_message = "Private subnets must never auto-assign public IPv4 addresses."
    }
  }
}
```

`precondition` runs before the resource operation using input variables and upstream data; `postcondition` runs after creation/update and can inspect `self` attributes returned by the provider.

## Dependency Graph: Implicit vs. Explicit (`depends_on`)

OpenTofu builds a Directed Acyclic Graph (DAG) of all resources, data sources, modules, and outputs to maximize parallelism while preserving correctness.

### Implicit Dependencies

Whenever an expression in resource B references an attribute of resource A (such as `subnet_id = aws_subnet.private.id`), OpenTofu infers a dependency edge `A -> B`. Implicit dependencies are granular, self-documenting, and allow OpenTofu to know exactly which attributes are static versus `(known after apply)`.

### Explicit Dependencies (`depends_on`)

Use `depends_on` only when a hidden runtime dependency exists that is not expressed in HCL attributes—for example, an IAM role policy attachment that must propagate before an application container starts, even though the container only references the role ARN:

```hcl
resource "aws_iam_role_policy_attachment" "worker_s3" {
  role       = aws_iam_role.worker.name
  policy_arn = aws_iam_policy.s3_read.arn
}

resource "aws_ecs_service" "worker" {
  name            = "worker"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.worker.arn

  # No attribute of aws_iam_role_policy_attachment is passed to aws_ecs_service,
  # yet the task fails to pull config from S3 if the policy isn't attached first.
  depends_on = [aws_iam_role_policy_attachment.worker_s3]
}
```

### Dependency Failure Modes

1. **Graph cycles**: Resource A references Resource B while Resource B references Resource A (often via security group rules referencing each other inline). Break cycles by extracting separate `aws_vpc_security_group_ingress_rule` / `egress_rule` resources.
2. **Overusing `depends_on` on `module` blocks**: Adding `depends_on = [module.iam]` to `module "app"` forces OpenTofu to defer *every* `data` source and resource inside `module.app` until `module.iam` finishes applying. This degrades plan readability by marking unrelated attributes as `(known after apply)` and can force unnecessary recreations.
3. **Name collisions under `create_before_destroy`**: Enabling `create_before_destroy = true` on a resource with a hardcoded `name` causes `AlreadyExists` errors during replacement. Always pair `create_before_destroy = true` with `name_prefix` or content-hashed names.
4. **`create_before_destroy` mismatch**: If parent `P` has `create_before_destroy = false` (default) and child `C` (referencing `P.id`) has `create_before_destroy = true`, OpenTofu will reject the configuration with a cycle/lifecycle conflict unless `P` also enables `create_before_destroy = true`.
