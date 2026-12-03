---
title: 'The OpenTofu Story: From Terraform to Open Source'
---

# The OpenTofu Story: From Terraform to Open Source

Declarative Infrastructure as Code (IaC) solves a specific distributed-systems problem: converging live cloud APIs toward a desired topology without writing brittle, order-dependent imperative scripts. Instead of coding `create_vpc()`, `wait_for_vpc()`, and `if (!subnet_exists) create_subnet()`, you declare the end state in configuration files, and an engine computes the minimal diff against recorded state and executes API calls in topological order.

For a decade, HashiCorp Terraform defined that workflow. In August 2023, HashiCorp relicensed Terraform from the Mozilla Public License 2.0 (MPL-2.0) to the Business Source License 1.1 (BSL 1.1), restricting commercial use by third-party platforms and managed services. Because MPL-2.0 grants irrevocable rights to existing versions, a coalition of infrastructure vendors and maintainers forked Terraform 1.5.x—first as OpenTF, then as **OpenTofu** under the Linux Foundation and the Cloud Native Computing Foundation (CNCF).

## Why the Fork Happened and How Governance Works

The BSL 1.1 license introduced legal ambiguity for any organization building internal developer platforms, CI/CD wrappers, or commercial SaaS tooling around Terraform. Even when an organization did not sell a competing IaC cloud, legal teams had to evaluate whether internal platform engineering portals fell under "competing offering" clauses.

OpenTofu resolved that risk by committing to **MPL-2.0 permanently** under neutral foundation governance:

| Dimension | Terraform (1.6+) | OpenTofu (1.6+) |
| :--- | :--- | :--- |
| **License** | BSL 1.1 (source-available) | MPL-2.0 (OSI-approved open source) |
| **Stewardship** | HashiCorp / IBM | Linux Foundation / CNCF |
| **Default Registry** | `registry.terraform.io` | `registry.opentofu.org` |
| **CLI Binary** | `terraform` | `tofu` |
| **State & Plan Encryption** | Not built into OSS CLI | Native client-side encryption (`encryption` block) |
| **Early Variable Evaluation** | Not supported in `backend` / `module` | Supported in `backend`, `module.source`, `module.version` |
| **File Extension Precedence** | `.tf` / `.tf.json` | `.tofu` / `.tofu.json` override `.tf` / `.tf.json` |

> [!NOTE]
> OpenTofu maintains wire-protocol and state-format compatibility with Terraform 1.5.x providers and modules while shipping independent language, security, and distribution features in 1.6 through 1.10+.

## The OpenTofu Registry and Supply-Chain Trust

OpenTofu operates `registry.opentofu.org`, an open-source, CDN-backed registry whose index is backed by a public Git repository. When you run `tofu init`, OpenTofu resolves unqualified provider addresses (such as `hashicorp/aws` or `opentofu/aws`) against `registry.opentofu.org` rather than `registry.terraform.io`.

Provider binaries themselves are still fetched from the upstream publisher's GitHub Releases (or mirrored in an OCI registry), and OpenTofu verifies every downloaded archive against:

1. **SHA-256 checksums** published by the provider maintainer.
2. **GPG signatures** verified against the maintainer's public key distributed by the registry.
3. **`.terraform.lock.hcl`**, which pins exact provider versions and multi-platform cryptographic hashes (`h1:` and `zh:` prefixes) in your repository.

For airgapped or regulated environments, OpenTofu also supports distributing providers and modules via standard OCI container registries, covered in [OCI Registries and Airgapped Mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md).

## Key OpenTofu Capabilities (2025–2026)

OpenTofu did not freeze at Terraform 1.5. Production teams adopting OpenTofu rely on several capabilities that solve long-standing operational pain points:

### Client-Side State and Plan Encryption

Cloud object stores (S3, GCS, Azure Blob) encrypt data at rest with server-side keys, meaning anyone with bucket read permissions or a compromised state-backend role can read plaintext secrets stored in state. OpenTofu allows configuring **client-side encryption** directly in the `terraform {}` block using PBKDF2 passphrases, AWS KMS, GCP KMS, Azure Key Vault, or OpenBao/Vault transit keys:

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "state_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/1234abcd-12ab-34cd-56ef-1234567890ab"
      region     = "us-east-1"
    }

    method "aes_gcm" "encrypted" {
      keys = key_provider.aws_kms.state_key
    }

    state {
      method   = method.aes_gcm.encrypted
      enforced = true
    }

    plan {
      method   = method.aes_gcm.encrypted
      enforced = true
    }
  }
}
```

With `enforced = true`, OpenTofu refuses to read or write unencrypted state or plan artifacts, preventing accidental downgrade attacks.

### Early Variable and Local Evaluation

Historically, `terraform.backend` blocks and `module` `source`/`version` attributes had to be static literals—forcing teams to maintain brittle wrapper scripts, `sed` pipelines, or `-backend-config` flags. OpenTofu evaluates `var.*` and `local.*` early in the initialization graph so you can parameterize backends and module versions natively:

```hcl
variable "environment" {
  type    = string
  default = "prod"
}

terraform {
  backend "s3" {
    bucket       = "acme-tfstate-${var.environment}"
    key          = "network/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}
```

### Native `.tofu` Override Files

OpenTofu loads both `*.tf` and `*.tofu` files. When `main.tf` and `main.tofu` coexist in the same directory, OpenTofu loads `main.tofu` and skips `main.tf` (and similarly for `.tofu.json` over `.tf.json`). Module authors who still support Terraform users can keep standard HCL in `*.tf` and place OpenTofu-specific features—such as `encryption` blocks or `ephemeral` values—in `*.tofu` files without breaking downstream consumers.

## Migrating from Terraform to OpenTofu

For projects on Terraform 1.5.x or earlier, migration is a binary swap followed by re-initialization:

```bash
# 1. Back up current state before touching anything
terraform state pull > pre-tofu-backup.tfstate

# 2. Initialize with OpenTofu (updates .terraform/ and verifies .terraform.lock.hcl)
tofu init -upgrade=false

# 3. Verify zero unintended changes
tofu plan -detailed-exitcode
```

`tofu plan -detailed-exitcode` exits with `0` when no changes are needed, `1` on error, and `2` if a diff exists.

> [!WARNING]
> Do not run `terraform apply` and `tofu apply` interchangeably on the same state file after enabling OpenTofu-only features (such as client-side state encryption or `removed` blocks with newer state metadata). Terraform cannot decrypt OpenTofu-encrypted state and will fail with a JSON parse error.

### Common Migration Failure Modes

1. **State Version Drift from Terraform 1.6+**: If a state file was already written by Terraform 1.7+ using newer state-format fields, inspect the `terraform_version` field in your state backup and test `tofu plan` in a non-destructive CI job before switching production pipelines.
2. **Locked Registry Hostnames in `.terraform.lock.hcl`**: Older lockfiles record `provider "registry.terraform.io/hashicorp/aws"`. OpenTofu automatically maps `registry.terraform.io` entries when resolving `hashicorp/aws`, or you can regenerate hashes cleanly with `tofu providers lock -platform=linux_amd64 -platform=darwin_arm64`.
3. **Missing `.gitignore` for State Backups**: Running `terraform state pull > pre-tofu-backup.tfstate` inside a working tree risks committing secrets if `*.tfstate*` is not ignored. Always store manual backups outside the Git working directory or encrypt them immediately.

Next, examine how OpenTofu Core, provider gRPC plugins, and state backends interact in [Architecture and Core Concepts](02-architecture-and-core-concepts.md), then set up a clean toolchain and repository layout in [Installation and Project Structure](03-installation-and-project-structure.md).
