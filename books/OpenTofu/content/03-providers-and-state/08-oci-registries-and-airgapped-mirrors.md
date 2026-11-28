---
title: OCI Registries, Plugin Caching, and Air-Gapped Mirrors
---

# OCI Registries, Plugin Caching, and Air-Gapped Mirrors

Every `tofu init` in a default workspace reaches out to public registries over the internet. In production CI runners, regulated environments, and air-gapped networks, public downloads are either too slow, blocked by egress firewalls, or forbidden by supply-chain policy. This chapter covers distributing modules through OCI registries, speeding up builds safely with `.tofurc` plugin caching, and running OpenTofu 1.13.2 completely offline with provider mirrors.

![Distributing OpenTofu modules via OCI registries and mirroring providers to an internal artifact tier consumed by air-gapped runners configured with .tofurc.](../../images/diagram-opentofu-oci-airgap.svg)

## Learning goals

- Package, sign, and consume OpenTofu modules from an OCI container registry (`oci://`)
- Configure `plugin_cache_dir` in `.tofurc` without breaking `.terraform.lock.hcl`
- Build and verify a multi-platform provider mirror for air-gapped networks
- Enforce strict offline resolution by disabling `direct {}` in `provider_installation`

## Distributing Modules via OCI Registries

Since OpenTofu 1.10 (and refined in the 1.13 series), OpenTofu natively pulls modules from any OCI-compliant registry (GitHub Container Registry, Harbor, AWS ECR, Google Artifact Registry, or JFrog Artifactory) using the `oci://` source scheme. You no longer need a separate Terraform Registry API server just to version internal modules.

### Packaging and Pushing a Module with ORAS

Package a clean module directory (excluding `.terraform/` and state files) into a compressed tar archive and push it using the OpenTofu module media type:

```bash
# Package the module directory
tar -czf network-module-1.4.0.tar.gz -C modules/network .

# Push to an OCI registry with the OpenTofu module artifact and layer media types
oras push ghcr.io/acme/tofu-modules/network:1.4.0 \
  --artifact-type application/vnd.opentofu.modulepkg \
  network-module-1.4.0.tar.gz:application/vnd.opentofu.modulepkg.tar.gz
```

If your organization enforces supply-chain signing, sign the pushed digest immediately with `cosign`:

```bash
cosign sign ghcr.io/acme/tofu-modules/network@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
```

### Consuming OCI Modules in HCL

Reference the artifact in a `module` block with `oci://` and pin an explicit tag or immutable digest:

```hcl
module "network" {
  source = "oci://ghcr.io/acme/tofu-modules/network?tag=1.4.0"

  vpc_cidr = "10.20.0.0/16"
}
```

For maximum immutability in production roots, pin by SHA256 digest instead of a mutable tag:

```hcl
module "network" {
  source = "oci://ghcr.io/acme/tofu-modules/network@sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

  vpc_cidr = "10.20.0.0/16"
}
```

Authenticate `tofu init` to private OCI registries using standard Docker credential helpers (`~/.docker/config.json` or `docker login` / `oras login` in CI) or `TF_CLI_CONFIG_FILE` credential blocks.

> [!NOTE]
> **OpenTofu vs Terraform.** Native `oci://` module sources are an OpenTofu feature (introduced in 1.10) and are not supported by upstream Terraform. Keep `required_version = "~> 1.13.0"` in roots that use `oci://` so older binaries fail immediately with a clear version error.

## CLI Configuration (`.tofurc`) and Plugin Caching

OpenTofu reads CLI configuration from `~/.tofurc` (or `~/.terraformrc` if `~/.tofurc` is absent) or from the path in `TF_CLI_CONFIG_FILE`.

### Speeding Up `tofu init` With `plugin_cache_dir`

Downloading large providers like `hashicorp/aws` (hundreds of megabytes) on every CI job or worktree wastes bandwidth and time. Enabling a shared plugin cache lets OpenTofu reuse unpacked provider binaries across directories:

```hcl
# ~/.tofurc
plugin_cache_dir = "$HOME/.cache/opentofu/plugins"

# Allow caching even when a root already has a .terraform.lock.hcl
plugin_cache_may_break_dependency_locking = true
```

When `plugin_cache_dir` is active, OpenTofu symlinks (or copies on filesystems without symlinks) matching provider versions from the cache into `.terraform/providers/` instead of re-downloading them.

> [!WARNING]
> **Watch the lockfile trap.** By default, OpenTofu refuses to populate `.terraform.lock.hcl` hashes from cached binaries unless all `h1:` and `zh:` hashes are present. Always generate `.terraform.lock.hcl` cleanly on a developer machine or build step with `tofu providers lock`, commit it to git, and run CI with `tofu init -lockfile=readonly`. Also never share a single `plugin_cache_dir` concurrently across parallel `tofu init` processes on the same host without serialization, because two writers unpacking the same binary directory simultaneously can corrupt files.

### Multi-Platform Lockfiles

Developers often run `darwin_arm64` laptops while CI runs `linux_amd64` (or `linux_arm64`) containers. Populate hashes for every target OS/architecture in `.terraform.lock.hcl` in one commit:

```bash
tofu providers lock \
  -platform=linux_amd64 \
  -platform=linux_arm64 \
  -platform=darwin_arm64
```

## Air-Gapped Provider Mirrors

In isolated enclaves or VPC-restricted CI runners without public internet access, `tofu init` must resolve every provider locally or from an internal HTTPS mirror.

### Step 1: Build the Mirror Bundle on a Connected Host

Use `tofu providers mirror` from a directory containing your `required_providers` definitions. Specify every target platform your runners use:

```bash
mkdir -p /tmp/provider-mirror

tofu providers mirror \
  -platform=linux_amd64 \
  -platform=linux_arm64 \
  /tmp/provider-mirror
```

This creates a standard directory hierarchy inside `/tmp/provider-mirror`:

```text
/tmp/provider-mirror/
└── registry.opentofu.org/
    └── hashicorp/
        └── random/
            ├── 3.7.2.json
            ├── index.json
            └── terraform-provider-random_3.7.2_linux_amd64.zip
```

Transfer `/tmp/provider-mirror` across your air-gap boundary (for example via an internal artifact repository, bastion bundle, or read-only container layer).

### Step 2: Serve via Filesystem Mirror or HTTPS Network Mirror

You have two ways to expose the bundle inside the isolated network:

| Mirror Type | Best For | Requirements |
|-------------|----------|--------------|
| `filesystem_mirror` | Baked into CI runner images, bastion hosts, NFS mounts | Local directory path only; zero extra services |
| `network_mirror` | Shared enterprise runners, Kubernetes pods | Any static HTTPS server (Nginx, S3 + TLS, Artifactory) serving the exact `mirror` directory layout |

### Step 3: Lock Down `.tofurc` (`provider_installation`)

Configure `~/.tofurc` (or `/etc/tofurc` / `TF_CLI_CONFIG_FILE`) on the air-gapped runner with an explicit `provider_installation` block. Crucially, **omit `direct {}`** (or restrict it with `exclude = ["*/*"]`) so OpenTofu never attempts an outbound lookup to `registry.opentofu.org`:

```hcl
# /etc/opentofu/airgap.tofurc
provider_installation {
  filesystem_mirror {
    path    = "/opt/opentofu/provider-mirror"
    include = ["registry.opentofu.org/*/*", "registry.terraform.io/*/*"]
  }

  # Optional: fallback to an internal HTTPS mirror for providers not baked into the image
  network_mirror {
    url     = "https://mirror.internal.example.net/opentofu-providers/"
    include = ["registry.opentofu.org/acme/*"]
  }

  # Never contact public registries directly
  direct {
    exclude = ["*/*"]
  }
}
```

Run `tofu init` with `TF_CLI_CONFIG_FILE=/etc/opentofu/airgap.tofurc`:

```bash
export TF_CLI_CONFIG_FILE=/etc/opentofu/airgap.tofurc
tofu init -lockfile=readonly
```

OpenTofu reads the mirror index, unpacks the archive, and verifies its `h1:` SHA256 digest against the committed `.terraform.lock.hcl`. If a provider binary was tampered with in transit, `tofu init` aborts immediately.

> [!IMPORTANT]
> If your internal `network_mirror` uses a private corporate Certificate Authority, install that CA bundle in the runner's system trust store (for example `/etc/ssl/certs/` on Debian/Ubuntu) before running `tofu init`.

## Hands-on Verification: Local Offline Mirror Test

You can verify an air-gapped setup on a single Linux/macOS workstation using `hashicorp/random`:

```bash
# 1. Create a workspace and lockfile
mkdir -p /tmp/airgap-demo && cd /tmp/airgap-demo
cat <<'EOF' > main.tf
terraform {
  required_version = "~> 1.13.0"
  required_providers {
    random = { source = "hashicorp/random", version = "3.7.2" }
  }
}
resource "random_pet" "offline" {
  length = 2
}
EOF

tofu providers lock -platform=linux_amd64 -platform=darwin_arm64
tofu providers mirror -platform=linux_amd64 -platform=darwin_arm64 /tmp/airgap-mirror

# 2. Write an offline-only .tofurc
cat <<'EOF' > /tmp/airgap.tofurc
provider_installation {
  filesystem_mirror {
    path    = "/tmp/airgap-mirror"
    include = ["*/*"]
  }
  direct {
    exclude = ["*/*"]
  }
}
EOF

# 3. Clean .terraform and verify offline init succeeds with readonly lockfile
rm -rf .terraform
TF_CLI_CONFIG_FILE=/tmp/airgap.tofurc tofu init -lockfile=readonly
TF_CLI_CONFIG_FILE=/tmp/airgap.tofurc tofu plan
```

Notice in the `tofu init` output that OpenTofu installs `hashicorp/random` from `/tmp/airgap-mirror` without any network call, and fails loudly if you bump the version in `main.tf` to one absent from the mirror.

## Summary

- Publish internal modules to any OCI registry with `oras push` and consume them with `oci://` tag or `@sha256:` digest pins.
- Use `plugin_cache_dir` carefully alongside committed multi-platform `.terraform.lock.hcl` files and `-lockfile=readonly` in CI.
- Build offline provider bundles with `tofu providers mirror` and disable `direct {}` in `.tofurc` so air-gapped runners fail closed rather than leaking DNS/HTTPS lookups to public registries.
