---
title: OCI Registries, Plugin Caching, and Air-Gapped Mirrors
---

# OCI Registries, Plugin Caching, and Air-Gapped Mirrors

Production environments with strict egress controls, reproducible build requirements, or high-concurrency CI runners cannot rely on downloading uncached providers and modules from public registries on every `tofu init`. OpenTofu 1.10+ unifies module distribution and provider mirroring around Open Container Initiative (OCI) registries alongside filesystem/network mirrors and concurrent-safe plugin caching.

![Distributing OpenTofu modules via OCI registries and mirroring providers to an internal artifact tier consumed by air-gapped runners configured with .tofurc.](../../images/diagram-opentofu-oci-airgap.svg)

## Distributing Modules via OCI Registries

OpenTofu natively supports the `oci://` module source scheme, allowing teams to publish immutable, signed module archives to the same container registries (Harbor, GitHub Container Registry, AWS ECR, Azure ACR, Artifact Registry) already used for container images:

```hcl
module "vpc" {
  source  = "oci://registry.internal.company.com/platform/modules/vpc"
  version = "~> 2.4.0"

  cidr_block = "10.20.0.0/16"
}
```

### Packaging and Pushing a Module Artifact

Package a module directory as an OCI artifact using `oras` (or an equivalent OCI client) and push it with an explicit semantic version tag:

```bash
tar -czf vpc-2.4.0.tar.gz -C ./modules/vpc .
oras push registry.internal.company.com/platform/modules/vpc:2.4.0 \
  --artifact-type application/vnd.opentofu.modulepkg \
  vpc-2.4.0.tar.gz:application/vnd.oci.image.layer.v1.tar+gzip
```

Because the artifact lives in an OCI registry, existing promotion pipelines (vulnerability scanning, Cosign signature verification, immutable tag retention) apply identically to infrastructure modules and application containers.

### Registry Authentication

OpenTofu automatically discovers credentials stored by `docker login`, `podman login`, or `oras login` in `~/.docker/config.json`. For headless CI runners or dedicated service accounts, configure credentials explicitly in `.tofurc`:

```hcl
oci_credentials "registry.internal.company.com" {
  username = var_or_env_robot_user
  password = var_or_env_robot_token
}
```

In practice, inject `oci_credentials` via a short-lived CI job token or cloud registry credential helper rather than committing static secrets into `.tofurc`.

## Mirroring Providers in Air-Gapped Environments

In an air-gapped or egress-restricted network, runners cannot reach `registry.opentofu.org`. Configure `provider_installation` in `~/.tofurc` (or point `TF_CLI_CONFIG_FILE` to a system-wide `/etc/opentofu/tofurc`) to redirect provider downloads to an internal mirror.

### OCI Provider Mirrors

With `oci_mirror`, OpenTofu pulls provider packages directly from an internal OCI registry using a `repository_template`:

```hcl
provider_installation {
  oci_mirror {
    repository_template = "registry.internal.company.com/opentofu-providers/${namespace}/${type}"
    include             = ["registry.opentofu.org/*/*"]
  }

  direct {
    exclude = ["*/*/*"]
  }
}
```

The template interpolates `${hostname}`, `${namespace}`, and `${type}` from the provider's canonical address. Setting `exclude = ["*/*/*"]` on `direct` guarantees that OpenTofu **never** attempts outbound connections to public registries—if a provider is missing from the internal mirror, `tofu init` fails immediately rather than hanging on a blocked firewall.

### Filesystem and Network Mirrors

When an OCI registry is unavailable on the isolated network, populate a classic filesystem mirror from a connected bastion host using `tofu providers mirror`:

```bash
# On a connected build host: download providers for target runner platforms
tofu providers mirror \
  -platform=linux_amd64 \
  -platform=linux_arm64 \
  /opt/tofu-mirror
```

Transfer `/opt/tofu-mirror` across the air gap (via approved artifact media or an internal HTTPS server) and point `.tofurc` to it:

```hcl
provider_installation {
  filesystem_mirror {
    path    = "/opt/tofu-mirror"
    include = ["registry.opentofu.org/*/*"]
  }

  direct {
    exclude = ["*/*/*"]
  }
}
```

> [!TIP]
> For multi-team organizations without an OCI provider mirror, serve the `tofu providers mirror` output directory behind an internal Nginx or S3-backed HTTPS endpoint and configure `network_mirror { url = "https://mirrors.internal.company.com/tofu/" }` instead of distributing local filesystems to every runner.

## Plugin Caching and Concurrency Safety

Every `tofu init` without a cache copies or downloads tens or hundreds of megabytes of provider binaries into `.terraform/providers/`. Enabling `plugin_cache_dir` shares a single read/write cache across workspaces:

```hcl
plugin_cache_dir = "$HOME/.tofurc.d/plugin-cache"
```

Alternatively, set the `TF_PLUGIN_CACHE_DIR` environment variable in CI runner images.

### Global Cache Locking

Prior to OpenTofu 1.10, running parallel `tofu init` processes against a shared `plugin_cache_dir` risked race conditions and corrupted provider binaries. OpenTofu 1.10+ acquires file-level locks on the global plugin cache so concurrent CI jobs on the same runner host safely share cached binaries without corrupting downloads.

### Lock File Interaction

By default, OpenTofu only reuses a cached provider if its checksum matches an entry in `.terraform.lock.hcl`. If `.terraform.lock.hcl` is absent or lacks hashes for the current platform, OpenTofu skips the cache and fetches from the registry/mirror so it can record complete upstream checksums.

Setting `plugin_cache_may_break_dependency_lock_file = true` bypasses that safeguard and lets OpenTofu populate `.terraform.lock.hcl` from the local cache alone:

```hcl
plugin_cache_dir                          = "/var/cache/opentofu/plugins"
plugin_cache_may_break_dependency_lock_file = false
```

> [!WARNING]
> Keep `plugin_cache_may_break_dependency_lock_file = false` in production CI/CD. Enabling it can cause `.terraform.lock.hcl` to omit `zh:` zip-archive hashes or trust unverified local cache contents, breaking `tofu init -lockfile=readonly` on other runners.

## Failure Modes and Diagnostics

### Silent Fallback to Public Registries

If `oci_mirror` or `filesystem_mirror` is configured without a matching `direct { exclude = [...] }` block, OpenTofu falls back to `direct` for any provider not matched by `include`. In an air-gapped VPC, this manifests as a multi-minute TLS timeout during `tofu init`. Always pair mirror blocks with an explicit `direct { exclude = ["*/*/*"] }` in air-gapped `.tofurc` files.

### Platform Hash Mismatches in Air-Gapped CI

Running `tofu providers mirror` only for `linux_amd64` when developers commit `.terraform.lock.hcl` from `darwin_arm64`—or when runners migrate to `linux_arm64` Graviton instances—causes `tofu init -lockfile=readonly` to fail. Always include every active developer and runner platform in both `tofu providers lock` and `tofu providers mirror`, as covered in [Providers, Resources, and Data Sources in Depth](06-providers-resources-data-sources.md).

### Expired OCI Credentials on Long-Running Runners

Cloud registries such as AWS ECR issue short-lived authorization tokens (12 hours). If a persistent CI runner caches `~/.docker/config.json` tokens beyond their TTL, `tofu init` fails with `401 Unauthorized` when pulling `oci://` modules or `oci_mirror` providers. Refresh registry credentials at the start of every CI job or configure a Docker credential helper (`ecr-login`, `gcloud`) on the runner host.
