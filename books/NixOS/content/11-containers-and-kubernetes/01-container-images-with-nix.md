---
title: Creating Container Images with Nix (dockerTools)
---

# Creating Container Images with Nix (dockerTools)

Traditional `Dockerfile` builds mutate an imperative base image through sequential package-manager runs (`apt-get update`, `apk add`), producing layers whose contents depend on upstream mirror state and execution timestamps. Nix builds OCI container images as pure derivations: every binary, shared library, and configuration file is resolved from pinned inputs, resulting in bit-for-bit reproducible images with zero package manager, shell, or compiler toolchain left in the runtime closure unless explicitly requested.

## OCI Image Anatomy and `dockerTools`

An OCI image consists of a JSON configuration manifest (entrypoint, environment variables, user, working directory) and an ordered stack of filesystem layer tarballs. `pkgs.dockerTools` in `nixpkgs` provides three primary builders, each trading off customization against build speed and layer deduplication:

| Builder | Layer Strategy | Requires KVM / QEMU | Best For |
| :--- | :--- | :--- | :--- |
| `buildImage` | Single layer (or manual `fromImage`) | Only if `runAsRoot` is set | Simple single-binary images or extending a base image |
| `buildLayeredImage` | Automatic graph-based layering (up to `maxLayers`) | No | Production microservices sharing common `/nix/store` paths |
| `streamLayeredImage` | Outputs a shell script that streams tarballs on stdout | No | CI pipelines pushing directly to registries via `skopeo` without disk `.tar.gz` |

## Minimal Image with `buildLayeredImage`

`dockerTools.buildLayeredImage` analyzes the runtime dependency graph of `contents` and distributes store paths across layers by popularity (number of reverse dependencies). Shared libraries such as `glibc` and `openssl` land in lower, stable layers, while your application binary sits in the top layer. When only application code changes, container registries reuse all lower layers.

```nix
# flake.nix (excerpt)
{
  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};

      app = pkgs.writeShellApplication {
        name = "api-server";
        runtimeInputs = [ pkgs.curl pkgs.jq ];
        text = ''
          exec ${pkgs.python3}/bin/python3 -m http.server 8080
        '';
      };
    in
    {
      packages.${system}.image = pkgs.dockerTools.buildLayeredImage {
        name = "registry.internal/platform/api-server";
        tag = "v1.4.0";
        maxLayers = 100;

        contents = [
          app
          pkgs.cacert
          pkgs.tzdata
          pkgs.dockerTools.fakeNss
        ];

        # Create /tmp with sticky bit and non-root ownership without needing runAsRoot
        extraCommands = ''
          mkdir -p tmp
          chmod 1777 tmp
        '';

        config = {
          Cmd = [ "${app}/bin/api-server" ];
          ExposedPorts = { "8080/tcp" = { }; };
          Env = [
            "SSL_CERT_FILE=${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
            "TZDIR=${pkgs.tzdata}/share/zoneinfo"
          ];
          User = "65534:65534";
        };
      };
    };
}
```

> [!IMPORTANT]
> Distroless Nix images do not include `/etc/passwd`, `/etc/group`, `/etc/nsswitch.conf`, `/tmp`, or CA certificates unless you add them. Always include `pkgs.dockerTools.fakeNss` (for user/DNS resolution in glibc/Go/Rust), `pkgs.cacert` with `SSL_CERT_FILE` (for outbound TLS), and a `1777` `/tmp` directory when applications write temporary files.

### Reproducible Timestamps

By default, `dockerTools` sets image creation timestamps to the Unix epoch (`1970-01-01T00:00:01Z`) so identical inputs produce identical SHA-256 image digests. If observability tools require a real timestamp, pass `created = "now";` only in non-reproducible tags, or pin `created` to the Git commit timestamp (`builtins.toString self.lastModified`).

## Streaming Images Without Disk Bloat (`streamLayeredImage`)

`buildLayeredImage` materializes a full `.tar.gz` archive inside `/nix/store`, duplicating every byte of the application closure and consuming significant CI disk I/O. `streamLayeredImage` instead builds a lightweight script that emits the uncompressed OCI tarball stream directly to `stdout`:

```nix
packages.x86_64-linux.image-stream = pkgs.dockerTools.streamLayeredImage {
  name = "registry.internal/platform/api-server";
  tag = "latest";
  contents = [ app pkgs.cacert pkgs.dockerTools.fakeNss ];
  config.Cmd = [ "${app}/bin/api-server" ];
};
```

Pipe the stream directly into `skopeo` to push to an OCI registry or load into a local daemon without writing an intermediate tarball:

```bash
# Push directly to an OCI registry in CI
nix run .#image-stream | skopeo copy --insecure-policy \
  docker-archive:/dev/stdin \
  docker://registry.internal/platform/api-server:v1.4.0

# Or load into local Docker / Podman
nix run .#image-stream | docker load
```

## Non-Root Users and `runAsRoot` Pitfalls

`dockerTools.buildImage` supports a `runAsRoot` script for running imperative commands like `useradd` or `chown`. However, `runAsRoot` boots a QEMU virtual machine during `nix build` to execute those commands as root. On CI runners without `/dev/kvm`, `runAsRoot` fails or stalls.

Prefer `fakeNss` (which provides `root` and `nobody` entries) or `dockerTools.binSh` + `extraCommands` (which runs in the normal Nix sandbox without QEMU):

```nix
# Custom non-root UID/GID without runAsRoot or KVM
nonRootEtc = pkgs.runCommand "nonroot-etc" { } ''
  mkdir -p $out/etc
  cat > $out/etc/passwd <<EOF
  root:x:0:0:root:/root:/bin/sh
  appuser:x:10001:10001:appuser:/home/appuser:/bin/sh
  EOF
  cat > $out/etc/group <<EOF
  root:x:0:
  appuser:x:10001:
  EOF
'';
```

Include `nonRootEtc` in `contents` and set `User = "10001:10001";` in `config`.

## Multi-Architecture Images (`amd64` + `arm64`)

Nix builds architecture-specific images (`packages.x86_64-linux.image-stream` and `packages.aarch64-linux.image-stream`). To publish a single multi-arch tag, push both architecture-specific images by digest or arch-suffixed tag, then assemble an OCI image index using `skopeo` or `docker manifest`:

```bash
# Push arch-specific streams
nix run .#packages.x86_64-linux.image-stream | \
  skopeo copy docker-archive:/dev/stdin docker://registry.internal/app:v1.4.0-amd64

nix run .#packages.aarch64-linux.image-stream | \
  skopeo copy docker-archive:/dev/stdin docker://registry.internal/app:v1.4.0-arm64

# Combine into a multi-arch OCI manifest list
docker buildx imagetools create -t registry.internal/app:v1.4.0 \
  registry.internal/app:v1.4.0-amd64 \
  registry.internal/app:v1.4.0-arm64
```

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| Outbound HTTPS fails in container | `x509: certificate signed by unknown authority` or TLS verify error | `pkgs.cacert` or `SSL_CERT_FILE` omitted from minimal image | Add `pkgs.cacert` to `contents` and set `SSL_CERT_FILE` in `config.Env` |
| DNS lookup or `getpwuid` crashes | `unknown user` or glibc NSS resolution failure | Missing `/etc/passwd`, `/etc/group`, or `/etc/nsswitch.conf` | Include `pkgs.dockerTools.fakeNss` (or custom `nonRootEtc`) in `contents` |
| `buildImage` fails in CI | `Could not access KVM kernel module` during build | Derivation uses `runAsRoot`, which requires QEMU/KVM | Replace `runAsRoot` with `extraCommands` and `buildLayeredImage` / `streamLayeredImage` |
| Layer limit exceeded | `buildLayeredImage` fails or merges everything into one layer | Closure has more unique paths than `maxLayers` (default 100, OCI max 125) | Increase `maxLayers` up to `125` or bundle static assets into fewer derivations |
| Read-only filesystem crash | App fails writing temp files or PIDs at runtime | `/tmp` or `/var/run` missing or owned by `root` when running as non-root `User` | Create `tmp` with `chmod 1777 tmp` in `extraCommands` and mount `emptyDir` in Kubernetes |
