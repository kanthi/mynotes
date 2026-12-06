# NixCon 2025 deep dives

Scaling NixOS across large monorepos and hardened boot chains exposes bottlenecks in two places: evaluator memory and latency when computing thousands of derivations, and early-boot trust boundaries between firmware, initrd, and `/nix/store`. Addressing both requires profiling the evaluator's thunk graph, understanding alternative Nix implementations, and adopting systemd-driven stage-1 boot with hardware-backed disk unlock.

## Evaluator internals and performance profiling

The Nix evaluator is a pure, lazy, dynamically typed functional interpreter. Expressions are parsed into an AST and reduced on demand into thunks (`Value` nodes) stored in a Boehm-garbage-collected heap. Because Nix is lazy, an unreferenced attribute in an `AttrSet` costs almost nothing, whereas forcing a large list or deeply nested attribute set—especially across multiple `import nixpkgs { ... }` calls—allocates gigabytes of short-lived thunks.

### Measuring evaluation cost and thunk allocation

Before optimizing Nix code, measure where time and memory are actually spent. Setting `NIX_SHOW_STATS=1` prints thunk allocations, attribute set counts, and GC statistics to stderr:

```bash
NIX_SHOW_STATS=1 nix eval .#nixosConfigurations.prod-web-01.config.system.build.toplevel.drvPath
```

To inspect call-site hotspots in recent Nix releases (including Nix 2.26+ and 2.36), enable the built-in evaluation profiler to emit a flamegraph-compatible stack trace:

```bash
nix eval --eval-profiler flamegraph --eval-profile-file eval.folded .#nixosConfigurations.prod-web-01.config.system.build.toplevel.drvPath
```

Common patterns that dominate flamegraphs include:

- **Repeated `import nixpkgs`**: Calling `import inputs.nixpkgs { inherit system; }` inside every sub-module or helper instantiates a fresh 20,000+ attribute `pkgs` fixpoint each time. Instantiate `pkgs` once per system and pass it down, or use `nixpkgs.lib.nixosSystem` with `pkgs` already configured.
- **Unbounded `lib.recursiveUpdate` chains**: Deeply merging large attribute sets inside `lib.foldl'` copies intermediate attribute sets quadratically. Prefer the module system's `lib.mkMerge` or flat `//` updates where possible.
- **String context accumulation**: Concatenating strings derived from store paths (`"${pkg}/bin/tool"`) attaches string contexts to every intermediate string, which must be scanned and deduplicated when instantiating `.drv` files.

### Import-From-Derivation (IFD) and evaluation blocking

Import-From-Derivation (IFD) occurs whenever evaluation reads a file produced by a derivation—for example, `builtins.fromJSON (builtins.readFile "${generatedJson}")`. Because the evaluator is single-threaded during thunk reduction, IFD pauses evaluation, dispatches a build to `nix-daemon`, waits for the build to finish, and only then resumes evaluation.

In CI pipelines evaluating dozens of hosts with `nix-eval-jobs`, a single IFD stalls worker threads and forces `--impure` or explicit IFD opt-in (`--allow-import-from-derivation`). Replace IFD with checked-in lockfiles (`pkgs.fetchFromGitHub`, `cargoLock.lockFile`) or [dynamic derivations](10-nixcon-2026-core-builds-and-stores.md) where supported.

For deeper coverage of evaluator data structures and GC tuning, see [the Nix evaluator](../08-internals/01-evaluator.md) and [Nix performance](../08-internals/04-nix-performance.md).

## Alternative evaluators: Lix and Tvix/Snix

The Nix language specification and store protocol are no longer tied to a single C++ codebase. Two alternative implementations reached production or advanced prototype maturity across 2024–2026:

| Implementation | Language | Primary design focus | Compatibility target |
| :--- | :--- | :--- | :--- |
| **Nix (CppNix)** | C++ | Reference CLI, daemon, flakes, CA/dynamic derivations | Upstream baseline |
| **Lix** | C++ / Meson | Correctness, async I/O, cleaner error diagnostics, backwards compatibility | Drop-in replacement for Nix 2.18+ |
| **Tvix / Snix** | Rust | Decoupled evaluator (`tvix-eval`), content-addressed store, bytecode VM | Language & nixpkgs eval parity |

### Lix in NixOS production

Lix maintains protocol and CLI compatibility with NixOS (`nix.package = pkgs.lix;`) while refactoring internal concurrency and error reporting. Stack traces in Lix omit redundant thunk frames and format option-type mismatches more clearly, reducing debugging time on complex NixOS module errors.

### Tvix / Snix architecture

Tvix (and its community fork Snix) replaces the tree-walking Boehm-GC interpreter with a Rust bytecode compiler and VM (`tvix-eval`), eliminating global GC pauses and decoupling evaluation from the local `/nix/store` daemon. Store paths are represented as content-addressed `castore` trees rather than opaque NAR streams, enabling lazy fetching of individual files over gRPC without downloading entire multi-gigabyte closures. See [alternative evaluators](../08-internals/14-alternative-evaluators-lix-tvix-snix.md) for conformance status.

## Systemd stage-1 initrd, UKIs, and TPM2 boot

Traditional NixOS stage-1 boot relied on a custom shell script (`stage-1-init.sh`) generated at build time. Modern NixOS deployments replace that script with `boot.initrd.systemd.enable = true`, running a real `systemd` PID 1 inside the initrd.

### Benefits of systemd stage-1

- **Parallel device and LUKS unlocking**: Storage discovery, `systemd-cryptsetup`, `systemd-networkd` (for remote SSH unlock via `boot.initrd.network`), and ZFS pool imports run as ordered systemd units rather than sequential shell loops.
- **Unified Credential and TPM2 support**: `systemd-cryptenroll` binds LUKS2 keyslots directly to TPM2 Platform Configuration Registers (PCRs), allowing unattended boot when the firmware and signed kernel are unmodified.

```nix
{ pkgs, ... }:
{
  boot.initrd.systemd.enable = true;

  # Expose an emergency shell only if explicitly requested; keep initrd minimal
  boot.initrd.systemd.emergencyAccess = false;

  # Enable TPM2 tools in stage-2 for enrollment
  security.tpm2 = {
    enable = true;
    pkcs11.enable = true;
    tctiEnvironment.enable = true;
  };
  environment.systemPackages = [ pkgs.tpm2-tools ];
}
```

### Unified Kernel Images (UKI) and Secure Boot with Lanzaboote

With `systemd-boot` alone, the kernel command line (`init=/nix/store/.../init`) and initrd are separate files on the unencrypted `/boot` EFI System Partition (ESP). An attacker with physical access could edit the loader entry to pass `init=/bin/sh`.

A **Unified Kernel Image (UKI)** bundles the kernel, initrd, kernel command line, and OS release metadata into a single PE binary signed with your Secure Boot keys. On NixOS, `lanzaboote` replaces `boot.loader.systemd-boot` to generate and sign UKIs for every NixOS generation:

1. Generate Secure Boot keys with `sbctl create-keys` (stored in `/var/lib/sbctl`).
2. Enable `boot.lanzaboote.enable = true` and `boot.lanzaboote.pkiBundle = "/var/lib/sbctl";`.
3. Rebuild, reboot into UEFI setup to enroll keys (`sbctl enroll-keys --microsoft` if dual-booting or using Option ROMs), and verify `bootctl status` reports `Secure Boot: enabled (user)`.

After Secure Boot is active, enroll the TPM2 keyslot against PCR 7 (Secure Boot policy) and PCR 11 (UKI phase measurements):

```bash
sudo systemd-cryptenroll --tpm2-device=auto --tpm2-pcrs=7+11 /dev/nvme0n1p2
```

> [!IMPORTANT]
> Keep a recovery passphrase in another LUKS2 keyslot (`systemd-cryptenroll --recovery-key /dev/nvme0n1p2`) stored offline. Firmware updates or motherboard replacements alter TPM2 PCRs and lock out TPM-only slots.

## Failure modes and diagnostics

- **Evaluator OOM on multi-host flakes**: Evaluating `nix flake check` across 30+ `nixosConfigurations` in one process accumulates every host's `pkgs` fixpoint in the Boehm heap. Use `nix-eval-jobs --workers 4 --max-memory-size 4096` so each worker evaluates a bounded subset of hosts in an isolated process.
- **Stage-1 systemd unit hangs at boot**: Missing NVMe, USB, or filesystem kernel modules (`boot.initrd.availableKernelModules`) leave `dev-disk-by\x2duuid-*.device` waiting for 90 seconds before dropping to an emergency shell. Test initrd boot paths in a VM before deploying with `nixos-rebuild build-vm`.
- **TPM2 auto-unlock breaks after BIOS update**: Updating UEFI firmware changes PCR 0–5; binding `--tpm2-pcrs=0+7` will prompt for the recovery passphrase after every BIOS flash. Prefer `--tpm2-pcrs=7` (Secure Boot state) or signed PCR 11 policies (`systemd-pcrlock`) when using UKIs.
- **IFD errors in pure CI**: Running `nix build` on an expression containing `builtins.readFile "${drv}"` fails with `error: cannot build '/nix/store/...drv' during evaluation because the option 'allow-import-from-derivation' is disabled`. Either pre-generate the artifact in the repository or refactor the build to avoid IFD.
