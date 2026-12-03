---
title: Installation and Project Structure
---

# Installation and Project Structure

A reproducible OpenTofu workflow starts with deterministic binary installation, verified provider locks, and a repository layout that separates environment state from reusable module logic.

## Installing OpenTofu

In production CI/CD and engineering workstations, install OpenTofu via signed system packages, a version manager such as `tenv`, or pinned container images.

### Package Managers and Standalone Installer

```bash
# macOS (Homebrew)
brew install opentofu

# Arch Linux
sudo pacman -S opentofu

# Debian / Ubuntu (official OpenTofu APT repository via installer script)
curl --proto '=https' --tlsv1.2 -fsSL https://get.opentofu.org/install-opentofu.sh -o install-opentofu.sh
chmod +x install-opentofu.sh
./install-opentofu.sh --install-method deb
rm -f install-opentofu.sh

# Verify installation
tofu version
```

For teams managing multiple repositories pinned to different OpenTofu minor versions (`1.8.x`, `1.9.x`, `1.10.x`), use **`tenv`**, which reads `.opentofu-version` files automatically:

```bash
# Pin the repository's OpenTofu version
echo "1.10.0" > .opentofu-version
tenv tofu install
```

In CI/CD pipelines, pin the official distroless/minimal image by digest or exact tag:

```yaml
image: ghcr.io/opentofu/opentofu:1.10.0-minimal
```

### CLI Configuration and Plugin Caching

OpenTofu reads `~/.tofurc` (or the path in `TF_CLI_CONFIG_FILE`) for local caching and mirror settings. Enabling `plugin_cache_dir` avoids re-downloading hundreds of megabytes of provider binaries across workspaces:

```hcl
# ~/.tofurc
plugin_cache_dir = "$HOME/.cache/opentofu/plugins"
```

```bash
mkdir -p ~/.cache/opentofu/plugins
```

> [!WARNING]
> Do not share a single `plugin_cache_dir` across concurrent `tofu init` processes on the same host without filesystem locking or `TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE=true` awareness. Parallel writes to the same cache directory can corrupt extracted provider binaries. In CI, either pre-populate a read-only cache or isolate caches per job.

## File Extensions: `.tofu` vs `.tf`

OpenTofu loads all `*.tf`, `*.tofu`, `*.tf.json`, and `*.tofu.json` files in the root directory of a module. When both a `.tf` and a `.tofu` file share the same base name (for example, `versions.tf` and `versions.tofu`), **OpenTofu loads only the `.tofu` file and ignores the `.tf` file**.

Use this precedence rule deliberately:
- Keep standard cross-compatible configuration in `*.tf`.
- Place OpenTofu-specific syntax—such as `encryption {}` blocks or `ephemeral` variable declarations—in `*.tofu` files if a shared module must remain parseable by legacy Terraform tooling.
- For greenfield OpenTofu-only repositories, either `*.tofu` or `*.tf` works consistently; pick one convention and enforce it in CI.

## Production Project Layout

A single root module containing all environments (dev, staging, prod) in one state file creates an unacceptable blast radius: a syntax error or state lock in dev blocks prod deployments. Separate state boundaries by environment while sharing logic through versioned modules.

```text
infra-platform/
├── .opentofu-version
├── .gitignore
├── modules/
│   └── vpc-network/
│       ├── main.tf
│       ├── variables.tf
│       ├── outputs.tf
│       ├── versions.tf
│       └── tests/
│           └── vpc.tftest.hcl
└── environments/
    ├── dev/
    │   ├── backend.tofu        # Remote state + client-side encryption
    │   ├── versions.tf         # required_version and required_providers
    │   ├── providers.tf        # Provider configuration (region, default_tags)
    │   ├── variables.tf
    │   ├── locals.tf
    │   ├── main.tf             # Composes modules/vpc-network, etc.
    │   ├── outputs.tf
    │   ├── terraform.tfvars    # Non-secret environment inputs
    │   └── .terraform.lock.hcl # Committed provider checksums
    └── prod/
        ├── backend.tofu
        ├── versions.tf
        ├── providers.tf
        ├── variables.tf
        ├── locals.tf
        ├── main.tf
        ├── outputs.tf
        ├── terraform.tfvars
        └── .terraform.lock.hcl
```

### Version Pinning in `versions.tf`

Always constrain both the OpenTofu CLI version and every provider using pessimistic (`~>`) constraints so `tofu init -upgrade` cannot pull a breaking major release:

```hcl
terraform {
  required_version = ">= 1.9.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}
```

## Multi-Platform Lockfiles and `.gitignore`

Commit `.terraform.lock.hcl` to Git. If developers work on macOS (`darwin_arm64`) while CI runs on Linux (`linux_amd64`), a lockfile generated on macOS alone will fail `tofu init -lockfile=readonly` in CI because the Linux binary hash is missing. Generate hashes for all target platforms up front:

```bash
tofu providers lock \
  -platform=linux_amd64 \
  -platform=linux_arm64 \
  -platform=darwin_arm64
```

Configure `.gitignore` to exclude local plugin directories, plaintext state, and binary plan files:

```gitignore
# Local .terraform directories
**/.terraform/*

# Never commit state files or backups (they contain secrets)
*.tfstate
*.tfstate.*

# Never commit saved binary plan files
*.tfplan
tfplan

# Exclude override files used only for local debugging
override.tf
override.tofu
*_override.tf
*_override.tofu

# Crash logs
crash.log
crash.*.log
```

## Common Setup Failure Modes

1. **Missing Platform Hashes in CI**: Running `tofu init` on macOS and pushing `.terraform.lock.hcl` without `-platform=linux_amd64` causes CI pipelines running `tofu init -lockfile=readonly` to fail. Fix by running `tofu providers lock` with all team and CI architectures.
2. **Accidental State Commits**: Initializing without a remote backend writes `terraform.tfstate` locally. Always configure `backend.tofu` before the first `tofu apply` and enforce `.gitignore` plus pre-commit secret scanning.
3. **Unpinned `required_providers`**: Omitting `version` in `required_providers` causes `tofu init` on a fresh machine without a lockfile to pull the latest major provider release, introducing unexpected resource replacement diffs.

For details on airgapped provider mirroring, see [OCI Registries and Airgapped Mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md). To start writing configuration blocks, continue to [HCL Syntax and Language Fundamentals](../02-language/04-hcl-syntax.md).
