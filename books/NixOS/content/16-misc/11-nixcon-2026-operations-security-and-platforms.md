# NixCon 2026: operations, security and platforms

Operating NixOS across a heterogeneous fleet requires automated rollback guarantees when network or firewall changes misfire, strict enforcement of `nix-daemon` trust boundaries, and predictable strategies for building across `x86_64-linux` and `aarch64-linux` targets. The operational tooling and security practices consolidated through 2026 turn atomic generation switching into verifiable fleet-wide primitives.

## Fleet operations and zero-downtime rollbacks

`nixos-rebuild switch --target-host` pushes a closure and activates it, but if the new configuration breaks `sshd`, drops the WireGuard interface, or misconfigures `nftables`, the operator is locked out until someone reaches a serial console.

### Magic rollback with `deploy-rs` and pull-based GitOps

Push-based tools like `deploy-rs` and `colmena` wrap `switch-to-configuration` with a watchdog timer (`confirmTimeout` / `magicRollback`):

1. `deploy-rs` copies the new system closure to the target and activates it with a background canary timer running on the target host.
2. Once activation finishes, the deploying client attempts to delete a sentinel file over SSH within `confirmTimeout` (default 30 seconds).
3. If the new firewall, DNS, or SSH configuration severed connectivity, the sentinel is never removed, and the target automatically activates the previous `/nix/var/nix/profiles/system` generation.

See [deploy-rs field notes](16-deploy-rs-field-notes.md) for full flake integration and multi-profile deployments.

For fleets behind NAT or air-gapped networks, pull-based GitOps daemons (such as `comin`) poll a signed Git branch from the target host itself, verify the commit signature, evaluate or fetch the pre-built store path from a binary cache, and switch locally—eliminating inbound SSH keys for deployment automation.

### Declarative partitioning and `impermanence`

Combining `disko` (declarative GPT/LUKS/ZFS/Btrfs partitioning) with `impermanence` (ephemeral root filesystem on `tmpfs` or a blank Btrfs snapshot rolled back at every boot) ensures no untracked state accumulates in `/etc` or `/var`. Only explicitly declared directories (`/var/lib/postgresql`, `/var/lib/ssh`) are bind-mounted from persistent storage:

```nix
{
  # Ephemeral root requires explicit persistence of host identity and state
  environment.persistence."/persist" = {
    hideMounts = true;
    directories = [
      "/var/log"
      "/var/lib/nixos"
      "/var/lib/systemd/coredump"
    ];
    files = [
      "/etc/machine-id"
      "/etc/ssh/ssh_host_ed25519_key"
      "/etc/ssh/ssh_host_ed25519_key.pub"
    ];
  };
}
```

> [!WARNING]
> On an `impermanence` host, forgetting to persist `/etc/machine-id` causes `systemd-journald` to treat every reboot as a new machine, breaking journal continuity and `systemd-creds` host key derivation.

## Supply chain security and trust boundaries

### `trusted-users` is equivalent to root

A common misconfiguration on multi-tenant build hosts or developer workstations is adding unprivileged accounts to `nix.settings.trusted-users`. Any user listed in `trusted-users` can instruct `nix-daemon` (which runs as `root`) to:

- Override `substituters` and `trusted-public-keys` for a single build, injecting arbitrary unsigned binaries into `/nix/store`.
- Set `extra-sandbox-paths` or disable `sandbox` per invocation, allowing a build script to read `/etc/shadow` or write to host paths.

Restrict `trusted-users` strictly to `[ "root" "@wheel" ]` (or `[ "root" ]` on shared servers) and place normal users and CI runners in `allowed-users`, which permits running builds against the configured `substituters` without altering trust policy.

### Reproducibility verification, SBOMs, and VEX

To audit whether a package built by a third-party cache matches a clean local build, re-run the build locally and compare outputs:

```bash
nix build --rebuild --keep-failed nixpkgs#hello
```

If the rebuilt output differs from the cached store path, Nix keeps the failed build directory and prints the path difference for inspection with `diffoscope`.

For fleet-wide CVE triage without false-positive alert fatigue, NixOS teams generate machine-readable Software Bills of Materials (SBOMs) from the runtime closure (`nix path-info -r /run/current-system`) and pair them with VEX (Vulnerability Exploitability eXchange) documents that record whether a vulnerable library is actually reachable or already patched in nixpkgs. See [NixOS VEX](../05-services-and-security/12-nixos-vex.md) and [vulnerability inventory across profiles](../05-services-and-security/13-vuln-inventory-across-profiles.md).

## Multi-platform builds and cross-compilation

Building `aarch64-linux` images from an `x86_64-linux` workstation or CI runner offers three distinct mechanisms, each with sharply different performance and compatibility profiles:

| Approach | Execution speed | Compatibility | Best suited for |
| :--- | :--- | :--- | :--- |
| **`binfmt_misc` QEMU** | Slow (5x–25x overhead) | High (runs target binaries) | Small packages, quick local tests, image assembly |
| **Remote builders (`ssh-ng://`)** | Native | 100% native | Heavy Rust/C++ builds, `nixos-test` VMs, CI |
| **Cross-compilation (`pkgsCross`)** | Native | Medium (some packages lack cross fixes) | Kernels, bootloaders, Go/C/Rust toolchains |

### Configuring remote builders

Offload `aarch64-linux` builds transparently to a native ARM64 builder over SSH without QEMU overhead:

```nix
{
  nix.distributedBuilds = true;
  nix.settings.builders-use-substitutes = true;

  nix.buildMachines = [
    {
      hostName = "arm64-builder.internal";
      system = "aarch64-linux";
      protocol = "ssh-ng";
      sshUser = "nix-builder";
      sshKey = "/etc/nix/builder_ed25519";
      maxJobs = 8;
      speedFactor = 2;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
    }
  ];
}
```

Enabling `builders-use-substitutes = true` lets the remote builder fetch already-cached dependencies directly from `cache.nixos.org` instead of uploading gigabytes of input closures over your SSH link.

### Configuring `binfmt_misc` emulation as a fallback

When no native builder is available, register QEMU user-space emulation in the kernel:

```nix
{
  boot.binfmt.emulatedSystems = [ "aarch64-linux" ];
}
```

## Failure modes in fleet and multi-platform ops

- **False-positive magic rollbacks on slow services**: If a database migration or large `systemd` unit takes longer than `confirmTimeout` during `nixos-rebuild` / `deploy-rs` activation, the watchdog triggers an unnecessary rollback mid-migration. Keep `ExecStartPost` health checks asynchronous or raise `confirmTimeout` for stateful hosts.
- **QEMU `binfmt_misc` crashes on Go/JVM/Node builds**: User-mode QEMU emulation struggles with multi-threaded garbage collectors and memory-mapped JIT regions, causing sporadic `SIGSEGV` or hangs in `aarch64-linux` builds on `x86_64` hosts. Route heavy builds to native remote builders or `pkgsCross.aarch64-multiplatform`.
- **Remote builder SSH host key rejection**: `nix-daemon` runs SSH as `root`, so `~/.ssh/known_hosts` in your personal user account is ignored. Populate `/root/.ssh/known_hosts` (or `programs.ssh.knownHosts` in NixOS configuration) with the builder's host key, otherwise distributed builds fail silently or hang on host-key verification.
- **Closure bloat from cross-compilation**: Referencing `pkgs.buildPackages` vs `pkgs` inconsistently inside custom derivations pulls both `x86_64` and `aarch64` toolchains into runtime closures. Inspect runtime dependencies with `nix why-depends /run/current-system <unexpected-store-path>`.
