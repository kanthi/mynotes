---
title: Why Nix exists
---

# Why Nix exists

Traditional Linux package managers (`apt`, `dnf`, `pacman`) mutate a single shared directory tree—`/usr/bin`, `/usr/lib`, `/etc`—in place. Because only one file can occupy `/usr/lib/libssl.so.3` at a time, installing, upgrading, or removing a package alters global state for every other program on the machine. Nix replaces in-place mutation with **content-isolated, input-addressed paths** in `/nix/store` and **hermetic build sandboxes**, turning package management and system configuration into pure functions of their inputs.

## The FHS Mutability Problem

The Filesystem Hierarchy Standard (FHS) assumes a single global namespace per system. That assumption breaks down under three everyday engineering pressures:

1. **Diamond dependency conflicts:** Service A requires `openssl 1.1` while Service B requires `openssl 3.0`. Under a shared `/usr/lib`, one must be containerized, vendored, or rewritten.
2. **Undeclared build impurities:** A build script running on a developer laptop discovers `/usr/include/zlib.h` or a global Python package that happens to be installed locally. The build succeeds on that machine and fails in CI—or silently links against the wrong ABI.
3. **Non-atomic upgrades and partial failures:** Interrupting `apt upgrade` or `dnf update` mid-transaction leaves binaries updated against old shared libraries, or config files half-migrated. Rollback is best-effort rather than structural.

Container images (OCI/Docker) work around FHS mutability by packaging an entire OS rootfs per service. That solves isolation at runtime, but container `Dockerfile`s remain imperative scripts: `apt-get update && apt-get install` depends on upstream mirror state at the exact second the layer builds, not on a cryptographic specification of inputs.

## The Three Faces of Nix

"Nix" refers to three distinct layers that work together but can be adopted independently:

![Three faces of Nix: expression language, content-isolated package manager, and declarative NixOS](../../images/nix-three-faces.svg)

| Layer | Role | Can Be Used Standalone? |
| :--- | :--- | :--- |
| **Nix Language** | Pure, lazy, functional language for describing build graphs and configurations | Yes (`nix eval`, `nix repl`) |
| **Nix Package Manager** | Daemon (`nix-daemon`), `/nix/store`, sandboxed builder, binary cache client | Yes, on any Linux distribution or macOS |
| **NixOS** | Linux distribution where kernel, initrd, systemd units, and `/etc` are generated from Nix expressions | Full OS (bare metal, VMs, cloud images) |

You can adopt the Nix package manager on Fedora, Ubuntu, or macOS to get reproducible developer shells (`nix develop`) without running NixOS as your operating system.

## Side-by-Side Coexistence vs Global Overwrite

Instead of installing files into `/usr/bin` or `/usr/lib`, Nix places every build output in its own directory under `/nix/store`:

![Traditional FHS mutable filesystem layout contrasted with Nix store side-by-side versioned paths](../../images/nix-traditional-vs-store.svg)

```text
/nix/store/
├── 1x8q9...-openssl-3.0.14/
│   └── lib/libssl.so.3
├── 9k4m2...-openssl-1.1.1w/
│   └── lib/libssl.so.1.1
├── 4v2p7...-python3-3.12.8/
│   └── bin/python3
└── 7n0r5...-ripgrep-14.1.1/
    └── bin/rg
```

The 32-character prefix is a cryptographic hash (truncated SHA-256 encoded in `nixbase32`) computed over **all inputs** to the build: source tarballs, compiler version, build flags, environment variables, and the hashes of all dependencies.

Because the hash changes whenever any input changes:

- Two versions of `openssl`—or two builds of the same version compiled with different flags—never collide.
- Binaries are patched during packaging so their ELF `RUNPATH` (or wrapper scripts) point directly to `/nix/store/<hash>-lib/lib` rather than `/usr/lib`.
- A user's `PATH` is just a symlink farm (a **profile**) pointing into `/nix/store`. Switching profiles or NixOS generations is an atomic symlink swap, not a file-by-file overwrite.

Inspecting a Nix-built binary with `ldd` confirms that it has zero dependency on `/usr/lib`:

```bash
nix build nixpkgs#ripgrep --no-link --print-out-paths
# /nix/store/...-ripgrep-14.1.1
ldd "$(nix path-info nixpkgs#ripgrep)/bin/rg"
```

Every shared library (`libc.so.6`, `libgcc_s.so.1`, `libpcre2-8.so.0`) resolves to an explicit `/nix/store/...` path.

## Evaluation vs Realization

Nix enforces reproducibility by splitting work into two phases:

![Two-phase Nix execution pipeline: pure evaluation to drv files followed by sandboxed realization to store outputs](../../images/nix-eval-realize.svg)

1. **Evaluation:** The Nix evaluator reads `.nix` files and computes a directed acyclic graph (DAG) of **derivations** (`.drv` files written to `/nix/store`). Evaluation is lazy and pure—it cannot read arbitrary environment variables or access the network (unless explicitly invoked with `--impure`).
2. **Realization:** `nix-daemon` reads a `.drv` file and either downloads a prebuilt, cryptographically signed binary from a cache (`cache.nixos.org`) or executes the build inside an isolated Linux sandbox.

Inside the build sandbox (enabled by default on NixOS and multi-user Linux installs):

- The filesystem contains only `/build`, `/nix/store/<declared-inputs>`, and minimal `/dev` and `/proc` nodes. `/usr`, `/home`, and `/etc` are invisible.
- Network namespaces are disabled (no internet access) for normal derivations. Only **Fixed-Output Derivations (FODs)**—such as `fetchurl` or `fetchFromGitHub`, where the exact output SHA-256 is known in advance—are permitted network access.
- File timestamps are reset to `1980-01-01` (or `SOURCE_DATE_EPOCH`) and builds run as unprivileged build users (`nixbld*`).

> [!IMPORTANT]
> If a build succeeds in the Nix sandbox, its declared inputs are guaranteed to be complete. No hidden `/usr/include` header or ambient network call can silently influence the output.

## Trade-offs and Failure Modes

Nix solves dependency hell and host drift, but introduces distinct operational trade-offs:

- **Prebuilt third-party binaries fail out of the box:** Dynamically linked binaries downloaded from vendor websites expect `/lib64/ld-linux-x86-64.so.2` and `/usr/lib`. On NixOS, running them directly fails with `No such file or directory` (meaning the ELF interpreter is missing, not the binary itself). Production remedies are patching ELF headers with `patchelf`, wrapping with `pkgs.buildFHSEnv`, or enabling `programs.nix-ld.enable = true`.
- **Disk consumption from multiple closures:** Keeping old generations and multiple library versions consumes significantly more disk than an FHS system. Schedule periodic garbage collection (`nix.gc.automatic = true`) and store deduplication (`nix.settings.auto-optimise-store = true`).
- **Evaluation memory and latency:** Evaluating full `nixpkgs` trees (over 100,000 packages) can consume several gigabytes of RAM if expressions force too many attributes. Use targeted flake attributes and understand laziness before writing large overlays.
- **Impure escape hatches:** Passing `--impure`, using `builtins.getEnv`, or referencing unpinned channels (`<nixpkgs>`) reintroduces host-dependent behavior and breaks reproducibility. Lock all inputs in `flake.lock`—covered in [The Nix store and closures](02-store-and-closures.md) and [Flakes and devShells](08-flakes-devshell.md).

Additional references: [An overview of Nix in practice](https://skip.house/blog/nix-in-practice), [Nix as a build system](http://www.chriswarbo.net/blog/2024-05-24-nix_build_system.html), [Nix and functional programming](https://www.tweag.io/blog/2022-07-14-taming-unix-with-nix/), [Nix introduction: concepts and commands](https://www.adaltas.com/en/2022/02/01/nix-introduction/).
