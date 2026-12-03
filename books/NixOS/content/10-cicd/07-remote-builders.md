---
title: Remote Builders
---

# Remote Builders

When a laptop, lightweight CI runner, or single-purpose edge host cannot satisfy the CPU, memory, or architecture requirements of a derivation, `nix-daemon` can offload builds to external machines over SSH. Remote building separates **evaluation** (which runs locally on the client) from **realization** (which executes inside the remote builder's sandbox), returning only the requested output store paths to the initiator.

## How Distributed Builds Work

During `nix build`, the local `nix-daemon` constructs the derivation graph (`.drv` files) and checks its local `/nix/store` and configured binary caches. For any derivation that must be built locally, the daemon inspects its `builders` list. If a remote builder matches the derivation's `system` and `requiredSystemFeatures`:

1. The local daemon opens a connection to the builder using the `ssh-ng://` protocol.
2. It uploads the `.drv` and any input store paths missing on the remote machine (unless `builders-use-substitutes` is enabled).
3. The remote `nix-daemon` executes the build in its own sandbox.
4. Once complete, the local daemon fetches the resulting output store paths back from the remote builder.

> [!IMPORTANT]
> Always use the `ssh-ng://` URI scheme rather than legacy `ssh://`. `ssh-ng://` speaks the modern Nix daemon wire protocol directly over `nix-daemon --stdio`, supporting multiplexed streaming, proper progress reporting, and avoiding legacy `nix-store --serve` lock contention.

## Configuring a Remote Builder Server

A NixOS host acting as a remote builder needs a dedicated unprivileged user for incoming SSH connections and permission for that user to submit builds to the local `nix-daemon`.

```nix
# builder-host.nix
{ ... }:
{
  users.users.nix-builder = {
    isNormalUser = true;
    createHome = false;
    openssh.authorizedKeys.keys = [
      # Restrict the key to prevent interactive shell access
      ''restrict,command="nix-daemon --stdio" ssh-ed25519 AAAA... ci-runner@prod''
    ];
  };

  nix.settings = {
    # Required so the builder user can import unsigned closures and run builds
    trusted-users = [ "nix-builder" ];

    # Tune concurrency based on host vCPU and RAM (e.g., 16 vCPU, 64 GB RAM)
    max-jobs = 8;
    cores = 4;
  };
}
```

Using `restrict,command="nix-daemon --stdio"` in `authorized_keys` disables port forwarding, X11 forwarding, agent forwarding, and PTY allocation, limiting the SSH key strictly to the Nix daemon protocol. Note that adding `nix-builder` to `trusted-users` grants it root-equivalent control over the Nix store on the builder host; isolate build hosts from sensitive workloads accordingly.

## Configuring the Client and CI Runner

On a NixOS client or CI host, configure `nix.distributedBuilds` and `nix.buildMachines`. Setting `builders-use-substitutes = true` is critical: it allows the remote builder to pull dependencies directly from binary caches (`cache.nixos.org` or your organization cache) instead of forcing the CI runner to upload gigabytes of build inputs over SSH.

```nix
# client-or-ci-runner.nix
{ ... }:
{
  nix.distributedBuilds = true;

  nix.settings = {
    builders-use-substitutes = true;
  };

  nix.buildMachines = [
    {
      hostName = "builder-x86.internal";
      sshUser = "nix-builder";
      sshKey = "/etc/nix/builder_ed25519";
      protocol = "ssh-ng";
      system = "x86_64-linux";
      maxJobs = 8;
      speedFactor = 2;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
      mandatoryFeatures = [ ];
    }
    {
      hostName = "builder-arm.internal";
      sshUser = "nix-builder";
      sshKey = "/etc/nix/builder_ed25519";
      protocol = "ssh-ng";
      systems = [ "aarch64-linux" ];
      maxJobs = 4;
      speedFactor = 1;
      supportedFeatures = [ "nixos-test" "big-parallel" "kvm" ];
    }
  ];

  # Pre-populate known_hosts so non-interactive builds never hang on TOFU prompts
  programs.ssh.knownHosts = {
    "builder-x86.internal".publicKey = "ssh-ed25519 AAAA...";
    "builder-arm.internal".publicKey = "ssh-ed25519 AAAA...";
  };
}
```

### Ephemeral Remote Builder Setup in Standard CI Containers

When running inside a non-NixOS container (such as GitHub Actions `ubuntu-24.04` or GitLab Docker runners), write `/etc/nix/machines` and pass the SSH key before invoking `nix build`:

```bash
umask 077
mkdir -p /etc/nix /root/.ssh
printf '%s\n' "$BUILDER_SSH_KEY" > /etc/nix/builder_ed25519
printf '%s\n' "$BUILDER_KNOWN_HOSTS" > /root/.ssh/known_hosts

cat <<EOF > /etc/nix/machines
ssh-ng://nix-builder@builder-x86.internal x86_64-linux /etc/nix/builder_ed25519 8 2 nixos-test,benchmark,big-parallel,kvm - -
EOF

# Disable local builds (max-jobs 0) to force all uncached derivations onto the remote builder
nix build .#nixosConfigurations.prod.config.system.build.toplevel \
  --max-jobs 0 \
  --builders-use-substitutes
```

Setting `--max-jobs 0` on the client guarantees that heavy builds (such as kernels, LLVM, or `nixosTest` VMs) never fall back to a small CI runner if the remote builder is momentarily busy.

> [!WARNING]
> Only set `--max-jobs 0` if `nix.buildMachines` covers every `system` and `requiredSystemFeatures` needed by your build, including `builtin` derivations or local trivial `writeText` steps if no remote builder is reachable. In most CI setups, `max-jobs = 0` works when the remote builder is healthy, because `nix` dispatches all non-trivial derivations to it.

## Native Remote Builders vs. `binfmt` Emulation

To build `aarch64-linux` images from an `x86_64-linux` CI runner, two options exist:

1. **QEMU `binfmt_misc` emulation** (`boot.binfmt.emulatedSystems = [ "aarch64-linux" ]`): Zero extra hardware, but compiles C/Rust/Go 5x–15x slower and breaks certain language runtimes or memory-heavy linkers under user-mode QEMU.
2. **Native `aarch64-linux` remote builder**: Evaluates the flake on `x86_64-linux` (fast) and dispatches `aarch64-linux` derivations to a native ARM64 server (e.g., AWS Graviton, Ampere Altra, or a dedicated ARM node).

Pairing `nix-eval-jobs` on an `x86_64-linux` coordinator with native `x86_64-linux` and `aarch64-linux` remote builders provides multi-architecture builds without emulation overhead.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| CI runner uplink saturated | Build stalls for minutes before remote build starts | `builders-use-substitutes` is `false` (the default in raw `nix.conf`), forcing client to upload all inputs | Set `builders-use-substitutes = true` on client and CI runner |
| SSH host key prompt hang | `nix build` hangs indefinitely in CI with no output | Builder host key is missing from `/etc/ssh/ssh_known_hosts` or `root/.ssh/known_hosts` | Populate `programs.ssh.knownHosts` or `/root/.ssh/known_hosts` via `ssh-keyscan` |
| Silent fallback to local build | Heavy derivation builds locally despite configured remote builder | Builder lacks a `supportedFeature` (e.g., `kvm` or `big-parallel`) required by the derivation | Add missing features to `supportedFeatures` in `buildMachines` / `/etc/nix/machines` |
| `cannot connect to daemon` | `ssh-ng://` fails immediately after SSH auth | `nix-daemon` socket permissions or `trusted-users` missing on builder | Add the SSH user to `nix.settings.trusted-users` on the remote builder |
| Build succeeds but outputs lost | Remote builder builds path, then client fails to fetch or reuse it | Builder garbage-collected paths mid-build or lacks signing key for downstream cache | Increase `min-free` / GC grace period on builders; push directly from builder to shared binary cache |

For end-to-end fleet and builder topologies, see [Binary Caches](01-binary-caches.md) and [Lab H1: Remote Builder and Harmonia Cache](../14-production-labs/06-lab-h1-remote-builder-and-harmonia-cache.md).
