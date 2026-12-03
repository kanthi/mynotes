---
title: Ephemeral Values and Write-Only Attributes
---

# Ephemeral Values and Write-Only Attributes

Traditionally, any value passed into a managed resource or read from a data source in OpenTofu was persisted in both the plan file and `terraform.tfstate`. Even when marked `sensitive = true`, database passwords, TLS private keys, and short-lived API tokens remained readable in state JSON. **Ephemeral values** and **write-only attributes** eliminate this exposure: ephemeral values exist strictly in memory during plan and apply and are never written to disk, while write-only attributes let managed resources consume those ephemeral values without storing them in state.

![OpenTofu ephemeral value flow showing an ephemeral source evaluated in memory and passed to a provider or write-only attribute while state and plan store null and only the version trigger.](../../images/diagram-opentofu-ephemeral-flow.svg)

## Ephemeral Values in OpenTofu

An ephemeral value is any expression derived from an `ephemeral` source—an `ephemeral` variable, an `ephemeral` resource block, or an `ephemeral` module output. Ephemerality propagates automatically: any `local` or expression that references an ephemeral value also becomes ephemeral.

### Ephemeral Variables and Outputs

Declare `ephemeral = true` on `variable` and `output` blocks to accept or return runtime-only secrets across root and child modules:

```hcl
variable "db_admin_password" {
  type      = string
  ephemeral = true
  sensitive = true
}

output "session_token" {
  value     = ephemeral.vault_kv_secret_v2.api.data["token"]
  ephemeral = true
}
```

> [!IMPORTANT]
> Ephemeral root-module outputs cannot be read via `tofu output` or `terraform_remote_state` after a run finishes, because they are never written to state. Use `ephemeral = true` outputs to pass temporary values between a child module and its parent during the same run.

### `ephemeral` Resource Blocks

Unlike `data` sources (which persist their read attributes into state) and managed `resource` blocks (which track lifecycle in state), an `ephemeral` block opens a short-lived resource in memory, provides its attributes during the run, and closes/cleans it up when the run ends:

```hcl
ephemeral "aws_secretsmanager_secret_version" "db_password" {
  secret_id = "prod/orders-db/master-password"
}

ephemeral "random_password" "generated" {
  length           = 32
  special          = true
  override_special = "!#$%&*()-_=+[]{}:?"
}
```

Common uses for `ephemeral` blocks include:

- Fetching short-lived credentials from Vault, AWS Secrets Manager, or GCP Secret Manager.
- Generating one-time passwords (`ephemeral "random_password"`) or ephemeral SSH/TLS material.
- Opening temporary network tunnels or provider sessions configured inside `provider` blocks.

## Rules and Constraints on Ephemeral Values

Because ephemeral values do not exist in plan or state files, OpenTofu enforces strict boundaries on where they can appear:

- **Allowed**: Inside `provider` blocks, `provisioner` / `connection` blocks, other `ephemeral` blocks, `locals`, `ephemeral = true` module `output`s, and **write-only attributes** on managed resources.
- **Forbidden**: Standard (non-write-only) managed resource attributes, `count`, `for_each`, `depends_on`, `lifecycle` conditions (`precondition`/`postcondition` that would leak or require state persistence), and non-ephemeral `output`s.

If you attempt to pass an ephemeral value into a standard resource attribute (such as `aws_db_instance.password`), OpenTofu rejects the configuration during `tofu validate` and `tofu plan` with a static error.

## Write-Only Attributes (`*_wo` and `*_wo_version`)

Managed resources still need to send secrets (such as an initial database password or secret payload) to cloud APIs during `apply`. Providers supporting OpenTofu's write-only attribute protocol expose pairs of attributes—conventionally named `<attr>_wo` and `<attr>_wo_version`:

- **`<attr>_wo`**: A write-only attribute that accepts ephemeral values. OpenTofu transmits it to the provider during `create` or `update`, then records `null` in the plan file and state file.
- **`<attr>_wo_version`**: A normal (non-ephemeral) integer or string stored in state. Because OpenTofu cannot diff a `null` write-only attribute between runs, incrementing `<attr>_wo_version` signals that `<attr>_wo` must be re-sent to the provider.

```hcl
ephemeral "aws_secretsmanager_secret_version" "db_creds" {
  secret_id = var.db_secret_id
}

resource "aws_db_instance" "orders" {
  identifier          = "orders-prod"
  engine              = "postgres"
  instance_class      = "db.t4g.medium"
  allocated_storage   = 50
  username            = "orders_admin"
  password_wo         = ephemeral.aws_secretsmanager_secret_version.db_creds.secret_string
  password_wo_version = var.db_password_version
}
```

### Rotating a Write-Only Secret

To rotate the database password in production:

1. Update the secret value in AWS Secrets Manager (or generate a new one out-of-band).
2. Increment `var.db_password_version` (for example, from `1` to `2`).
3. Run `tofu plan` and `tofu apply`. OpenTofu detects the change in `password_wo_version`, evaluates `ephemeral.aws_secretsmanager_secret_version.db_creds` in memory, sends the new `password_wo` to RDS, and stores only `password_wo_version = 2` and `password_wo = null` in state.

## Ephemeral Values in `provider` Blocks

Ephemeral blocks also eliminate the need to persist temporary provider tokens or assumed-role session secrets in state when configuring secondary providers (such as `kubernetes`, `helm`, or `postgresql`):

```hcl
ephemeral "aws_eks_cluster_auth" "main" {
  name = aws_eks_cluster.main.name
}

provider "kubernetes" {
  host                   = aws_eks_cluster.main.endpoint
  cluster_ca_certificate = base64decode(aws_eks_cluster.main.certificate_authority[0].data)
  token                  = ephemeral.aws_eks_cluster_auth.main.token
}
```

## Migration and Compatibility Pitfalls

- **Provider version requirements**: Write-only attributes require providers built against the updated provider protocol and newer provider releases (for example, recent `hashicorp/aws`, `hashicorp/azurerm`, and `hashicorp/google` versions). Check your provider schema before replacing `password` with `password_wo`.
- **Mutual exclusivity**: Standard attributes (`password`) and their write-only counterparts (`password_wo`) are mutually exclusive on a resource. Switching an existing resource from `password` to `password_wo` clears the old plaintext value from state on the next apply, provided you supply a matching `password_wo_version` to avoid unintended rotation.
- **Drift invisibility**: Because write-only attributes are never read back from the cloud API into state, out-of-band password changes in the cloud console will not show up in `tofu plan` unless `*_wo_version` is changed.
