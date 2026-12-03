---
title: 'Introduction: The Reproducibility Crisis'
---
# Introduction: The Reproducibility Crisis

Modern software systems fail in production for reasons that have nothing to do with application logic. A service passes every unit test on a developer laptop, passes CI, and crashes on a production node because a shared library minor version differed, an environment variable leaked from a base image, or a package manager resolved a newer transitive dependency three hours after the staging build ran.

## Anatomy of configuration drift

Traditional Linux distributions follow the Filesystem Hierarchy Standard (FHS), placing binaries in `/usr/bin`, shared libraries in `/usr/lib`, and configuration in `/etc`. Because these directories are global and mutable, every package installation mutates shared state:

1. **Implicit global dependencies**: A binary compiled against `libssl.so.3` resolves `/usr/lib/x86_64-linux-gnu/libssl.so.3` at runtime. Upgrading another unrelated package can overwrite that shared library, silently breaking existing binaries.
2. **Order-dependent state**: Running `apt upgrade` followed by `pip install` produces a different filesystem than installing in reverse order, even when starting from the same base OS.
3. **Partial failure states**: An interrupted upgrade leaves half-written files in `/usr` and inconsistent lockfiles in `/var/lib/dpkg`, with no atomic way to revert to the pre-upgrade state.

```bash
# On a traditional FHS host, binaries resolve mutable global paths
ldd "$(command -v curl)"
```

```text
linux-vdso.so.1 (0x00007fff...)
libcurl.so.4 => /lib/x86_64-linux-gnu/libcurl.so.4
libssl.so.3 => /lib/x86_64-linux-gnu/libssl.so.3
libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6
```

If any file in `/lib/x86_64-linux-gnu/` is replaced, every binary referencing it changes behavior without its own hash or version changing.

## Why conventional mitigations fall short

| Approach | What it solves | Where reproducibility breaks |
| :--- | :--- | :--- |
| Imperative scripts & Ansible | Automates repeatable host steps | Non-atomic; drift accumulates between runs; removing a line from a playbook does not remove the artifact from the host |
| Container images (`Dockerfile`) | Bundles userland into an OCI archive | `RUN apt-get update` and unpinned base tags are time-dependent; layer caching hides stale state; host kernel and daemon state remain unmanaged |
| Language lockfiles (`Cargo.lock`, `uv.lock`) | Pins language-level source versions | Build scripts still link against ambient host C libraries (`glibc`, `zlib`, `openssl`, `pkg-config`) and host compiler toolchains |
| Golden VM images (Packer) | Freezes a point-in-time disk snapshot | Slow rebuild cycles; opaque binary diffs; configuration changes require full image rebuilds and reboots |

> [!WARNING]
> A `Cargo.lock` or `package-lock.json` alone does not guarantee reproducible builds. Native extensions (`openssl-sys`, `psycopg2`, `node-gyp`) compile against headers and toolchains discovered on the host filesystem.

## Content-addressed isolation and atomic closures

Nix eliminates global mutable state by treating software builds as pure functions from inputs to outputs. Every package, configuration file, and system profile is stored in `/nix/store/<hash>-<name>`, where `<hash>` is a cryptographic digest computed over all inputs: source tarballs, compiler versions, build scripts, flags, and transitive dependencies.

```bash
# Every Nix binary links exclusively to immutable, hashed store paths
nix build nixpkgs#curl --no-link --print-out-paths
```

```text
/nix/store/9k2x...-curl-8.12.1-bin
```

Inspecting the dynamic linker dependencies of that binary shows zero references to `/usr/lib` or `/lib`:

```bash
ldd "$(nix path-info nixpkgs#curl.bin)/bin/curl"
```

```text
linux-vdso.so.1 (0x00007fff...)
libcurl.so.4 => /nix/store/4m8q...-curl-8.12.1/lib/libcurl.so.4
libssl.so.3 => /nix/store/7p1z...-openssl-3.4.1/lib/libssl.so.3
libc.so.6 => /nix/store/2v9a...-glibc-2.40-66/lib/libc.so.6
```

Because two different versions of `openssl` or `glibc` live in distinct `/nix/store` paths, multiple versions coexist without conflict. On NixOS, the entire operating system—kernel, initrd, systemd units, `/etc` files, and user packages—is built as a single derivation and activated atomically via symlink switch (`/run/current-system`).

## Reproducibility boundaries and failure modes

Nix provides strong build isolation, but reproducibility still breaks when boundaries are misconfigured:

1. **Impure evaluation escapes**: Passing `--impure`, reading `builtins.currentTime`, or referencing unpinned `<nixpkgs>` channels allows host state to influence evaluation. Production flakes must evaluate cleanly with `--pure-eval` (the default for flakes).
2. **Fixed-output derivations (FODs)**: Network fetchers (`fetchurl`, `fetchFromGitHub`) require an expected cryptographic hash (SRI format `sha256-...`). If an upstream tarball is silently mutated, the build fails with a hash mismatch rather than accepting tampered bytes.
3. **Non-deterministic build tools**: Compilers or packagers that embed current timestamps, build hostnames, or filesystem directory-traversal order inside binaries break bit-for-bit reproducibility even inside a sandbox. Nix mitigates this with `SOURCE_DATE_EPOCH`, sandboxed `/build` directories, and `nix-build --check` verification.
4. **Hardware and runtime state**: NixOS manages `/nix/store` and declarative `/etc` links, not mutable databases in `/var/lib/postgresql` or firmware NVRAM. Operational discipline requires separating stateless system closures from stateful data volumes.

> [!TIP]
> Verify bit-for-bit determinism of any custom derivation by running `nix build .#mypkg --rebuild` (or `nix-build --check`) to re-execute the build in a fresh sandbox and compare output hashes.

Next: [Lab 0 — Overview and Roles](01a-lab-overview-and-roles.md) defines the multi-role lab topology used throughout the book, or jump directly to [Why Nix Exists](../01-concepts/01-why-nix-exists.md).
