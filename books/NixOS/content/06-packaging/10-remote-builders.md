---
title: Remote builders
---

# Remote builders

Nix offloads derivation builds over SSH to remote machines when a local host lacks CPU cores, memory, or native support for the target architecture (such as building `aarch64-linux` images from an `x86_64-linux` laptop). Evaluation always happens on the client; only the derivation graph and required build inputs are dispatched to the builder.

## Architecture of remote builds

When `nix-daemon` schedules a derivation whose `system` or `requiredSystemFeatures` cannot be satisfied locally (or when local `max-jobs` is saturated or set to `0`), it opens an `ssh-ng://` connection to a configured builder:

1. **Evaluation (client)**: The client evaluates Nix expressions locally and writes `.drv` files to `/nix/store`.
2. **Closure transfer or substitution**: The client copies the `.drv` and input store paths to the builder, unless `builders-use-substitutes = true` is enabled, in which case the builder fetches missing inputs directly from configured binary caches.
3. **Sandboxed execution (builder)**: The builder's `nix-daemon` runs the build inside its sandbox and streams build logs back to the client.
4. **Output retrieval**: The client downloads the resulting output store paths from the builder over SSH.

> [!NOTE]
> Always use the `ssh-ng://` protocol rather than legacy `ssh://`. `ssh-ng://` speaks the modern Nix daemon protocol directly over SSH stdio, supporting progress bars, structured logs, and multiplexed store transfers.

## Configuring builders on NixOS and `nix.conf`

On NixOS, declare remote builders in `nix.buildMachines` and enable `nix.distributedBuilds`:

```nix
{
  nix.distributedBuilds = true;

  # Allow builders to pull inputs from cache.nixos.org instead of uploading from client
  nix.settings.builders-use-substitutes = true;

  nix.buildMachines = [
    {
      hostName = "builder-x86.internal";
      protocol = "ssh-ng";
      sshUser = "nixremote";
      sshKey = "/etc/nix/builder_ed25519";
      systems = [ "x86_64-linux" "i686-linux" ];
      maxJobs = 16;
      speedFactor = 4;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
      mandatoryFeatures = [ ];
      publicHostKey = "c3NoLWVkMjU1MTkgQUFBQUMzTnphQzFsWkRJMU5URTVBQUFBSU...=";
    }
    {
      hostName = "builder-arm.internal";
      protocol = "ssh-ng";
      sshUser = "nixremote";
      sshKey = "/etc/nix/builder_ed25519";
      systems = [ "aarch64-linux" ];
      maxJobs = 8;
      speedFactor = 2;
      supportedFeatures = [ "nixos-test" "big-parallel" "kvm" ];
    }
  ];
}
```

On non-NixOS Linux or macOS clients, Nix reads `/etc/nix/machines` with one builder per line (columns: `uri`, `systems`, `sshKey`, `maxJobs`, `speedFactor`, `supportedFeatures`, `mandatoryFeatures`, `publicHostKey`):

```text
ssh-ng://nixremote@builder-x86.internal x86_64-linux /etc/nix/builder_ed25519 16 4 nixos-test,benchmark,big-parallel,kvm - c3NoLWVkMjU1MTkg...
```

### Controlling local vs remote scheduling

- Set `maxJobs = 0` on a client (or pass `--max-jobs 0`) to force all builds onto remote builders, while still allowing trivial `preferLocalBuild = true` derivations (like wrapper scripts) to run locally.
- Use `mandatoryFeatures = [ "big-parallel" ]` on a high-memory machine so small builds stay local and only heavy derivations (such as LLVM, Chromium, or Rust workspaces) route to that builder.

## Hardening the builder endpoint

Because `nix-daemon` on the builder must accept `.drv` uploads and stream outputs, the SSH account used by clients (`nixremote`) needs permission to talk to the builder's daemon—but does **not** need an interactive shell.

On the builder NixOS host, create a dedicated user, add it to `nix.settings.trusted-users`, and restrict SSH authorized keys to `nix-daemon --stdio` or non-interactive options:

```nix
{
  users.users.nixremote = {
    isSystemUser = true;
    group = "nixremote";
    shell = pkgs.bashInteractive;
    openssh.authorizedKeys.keys = [
      ''restrict,command="nix-daemon --stdio" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI... client-builder-key''
    ];
  };
  users.groups.nixremote = {};

  nix.settings.trusted-users = [ "root" "nixremote" ];
}
```

> [!IMPORTANT]
> Restricting the authorized key with `command="nix-daemon --stdio"` prevents a compromised client from opening an interactive shell on the builder. Note that membership in `trusted-users` still grants the client ability to import arbitrary store paths and request builds, so only authorize trusted CI runners and developer workstations.

Verify connectivity from the client as `root` (since `nix-daemon` initiates the SSH connection as `root`, not as your interactive user):

```bash
sudo nix store ping --store "ssh-ng://nixremote@builder-x86.internal?ssh-key=/etc/nix/builder_ed25519"
```

## Cross-architecture and multi-platform builds

There are three distinct ways to build for another architecture such as `aarch64-linux` from `x86_64-linux`:

1. **Native remote builder (fastest)**: Route `aarch64-linux` derivations to an actual ARM64 server via `nix.buildMachines`. Zero emulation overhead.
2. **QEMU user-mode emulation (`binfmt_misc`)**: Enable `boot.binfmt.emulatedSystems = [ "aarch64-linux" ];` on an `x86_64-linux` NixOS host or builder. Easy to set up, but 5–15x slower than native hardware and prone to occasional QEMU syscall bugs in heavy runtimes (JVM, Node.js, Go race detector).
3. **Cross-compilation (`pkgsCross.aarch64-multiplatform`)**: Compiles on `x86_64-linux` targeting `aarch64-linux` using a cross-toolchain. Very fast, though not every package in Nixpkgs is cross-clean. See [15-cross-compilation-multiple-platforms.md](15-cross-compilation-multiple-platforms.md).

For deploying a single NixOS configuration without configuring `nix.buildMachines` permanently, `nixos-rebuild` supports ad-hoc `--build-host` and `--target-host` flags:

```bash
nixos-rebuild switch \
  --flake .#edge-node-01 \
  --build-host nixremote@builder-x86.internal \
  --target-host admin@edge-node-01.internal \
  --use-substitutes
```

## Failure modes and diagnostics

- **Host key verification failures (`Host key verification failed`)**: `nix-daemon` runs as `root` and reads `/root/.ssh/known_hosts`, ignoring your personal `~/.ssh/known_hosts`. Always supply `publicHostKey` (base64-encoded key from `/etc/ssh/ssh_host_ed25519_key.pub`) in `nix.buildMachines`, or pre-populate `/etc/ssh/ssh_known_hosts`.
- **Upload bottleneck from client**: If `builders-use-substitutes` is `false` (the default in raw `nix.conf`), a laptop on a slow uplink uploads gigabytes of `glibc`, `gcc`, and `rustc` to the builder. Always set `builders-use-substitutes = true` when the builder has fast access to [09-binary-caches.md](09-binary-caches.md).
- **OOM kills on shared builders**: Multiple clients hitting a single builder with `maxJobs = 16` and `cores = 0` (meaning all cores per job) can spawn 16 parallel C++ linkers and exhaust RAM. Cap per-job parallelism with `nix.settings.cores = 4;` and isolate the daemon with systemd resource limits (`systemd.services.nix-daemon.serviceConfig.MemoryHigh`).
- **Silent fallback to local build**: If a builder is unreachable or misconfigured, Nix logs `warning: unable to build on 'ssh-ng://...'` and falls back to building locally if `systems` matches. Test builder selection explicitly with `--max-jobs 0` during setup so misconfigurations fail loudly instead of silently burning local CPU.
