---
title: The Nix store and closures
---

# The Nix store and closures

Everything Nix builds, fetches, or generates lives under `/nix/store` as an immutable file or directory tree. Understanding how store paths are hashed, how Nix automatically discovers runtime dependencies, how binary caches substitute paths, and how garbage collection roots protect live systems is essential for keeping production hosts fast, small, and recoverable.

## Store Path Anatomy and Hashing

Every entry in `/nix/store` follows a strict naming format:

![Anatomy of a Nix store path showing store prefix, nixbase32 input hash, package name, and version](../../images/nix-store-path-anatomy.svg)

```text
/nix/store/6h8y7b5n1k9x3m2p4q8r7v0w1z3c5d6f-ripgrep-14.1.1
└────┬────┘ └──────────────┬───────────────┘ └──────┬──────┘
store dir         32-char nixbase32 hash       name + version
```

- **Store directory (`/nix/store`):** Owned by `root` (or `nix-daemon`), mounted read-only to unprivileged users. Files inside have permissions `0444` or `0555` and timestamps set to the Unix epoch (`1970-01-01 00:00:01 UTC`).
- **32-character `nixbase32` hash:** A truncated 160-bit SHA-256 digest encoded in a custom 32-character alphabet (`0-9a-df-np-sv-z`) that omits `e`, `o`, `u`, and `t` to reduce visual ambiguity and accidental offensive words.
- **Name suffix:** Human-readable label (`<pname>-<version>`) derived from the derivation's `name` attribute.

### Input-Addressed vs Fixed-Output Paths

For standard packages, the store hash is **input-addressed**: it hashes the `.drv` recipe (compiler, flags, sources, and all dependency store paths), not the resulting binary bytes. Changing a compiler flag or patching a single header in `glibc` changes the hash of `glibc` and cascades to every package built against it.

For source tarballs and `fetch*` helpers, Nix uses **Fixed-Output Derivations (FODs)**. An FOD specifies the expected cryptographic hash (`sha256` / SRI `hash`) of its output up front. Because the output hash is fixed, its store path depends *only* on the output hash and name—not on which mirror URL or `curl` version downloaded it. (Experimental `ca-derivations` extends this content-addressing to build outputs as well, avoiding rebuild cascades when a dependency rebuild produces identical bytes.)

## Closures and Runtime Reference Scanning

A package's **closure** is the complete directed acyclic graph (DAG) of store paths required at runtime—its direct dependencies, their dependencies, all the way down to `glibc` and `tzdata`.

![Directed acyclic closure graph from a top-level application down through shared runtime libraries to glibc](../../images/nix-closure-graph.svg)

Unlike RPM or Debian packages where maintainers manually declare `Depends:` lines in metadata, Nix discovers runtime dependencies automatically after a build finishes:

1. `nix-daemon` scans every file in the newly built output directory for any occurrence of a 32-character `nixbase32` hash belonging to one of its declared build inputs.
2. Any input hash found in an ELF binary's `RUNPATH`, a shebang (`#!/nix/store/.../bin/bash`), a wrapper script, or a configuration file is recorded in the Nix SQLite database (`/nix/var/nix/db/db.sqlite`) as a **runtime reference**.
3. Build-only tools (`cmake`, `gcc`, `pkg-config`) whose hashes do *not* appear in the output are excluded from the runtime closure.

### Inspecting Closures from the CLI

```bash
# Build a package and print its store path
RG_PATH=$(nix build nixpkgs#ripgrep --no-link --print-out-paths)

# Show immediate references (direct runtime dependencies)
nix path-info --references "$RG_PATH"

# Show the full transitive closure and total disk size (-S = closure size, -h = human)
nix path-info -Sh "$RG_PATH"

# List every path in the closure
nix path-info -r "$RG_PATH"
```

When a closure is unexpectedly large—for example, a small CLI tool pulling in `gcc` or `python3`—use `nix why-depends` to trace the exact file and byte offset creating the reference:

```bash
nix why-depends /run/current-system "$(nix path-info nixpkgs#gcc)"
```

## Substitution and Binary Caches

Before running a local build, `nix-daemon` checks configured binary caches (`substituters`, defaulting to `https://cache.nixos.org`) for the target store path hash.

![Evaluation and realization stages showing store path creation and binary cache substitution](../../images/nix-eval-realize.svg)

1. Nix requests `<hash>.narinfo` from the cache over HTTPS.
2. The `.narinfo` file contains the store path, its `References:` list, its compressed archive URL, the cryptographic **NAR hash** (a deterministic serialization of the directory tree, permissions, and symlinks), and one or more **Ed25519 signatures**.
3. If the signature matches `trusted-public-keys`, Nix downloads and unpacks the `.nar.xz`/`.nar.zst` archive directly into `/nix/store`, skipping compilation entirely.

```bash
# Verify store path integrity and signatures against local DB / trusted keys
nix store verify --all

# Copy a complete runtime closure to a remote host or S3 binary cache
nix copy --to ssh://ops@deploy-a "$RG_PATH"
```

## Garbage Collection Roots and Store Optimization

Store paths are never deleted when you uninstall a package or switch NixOS generations. Instead, unused paths remain in `/nix/store` until the **garbage collector** runs.

![Garbage collector root symlinks in /nix/var/nix/gcroots protecting live store closures from deletion](../../images/nix-gc-roots.svg)

A store path is **live** if and only if it is reachable from at least one **GC root** under `/nix/var/nix/gcroots/` (or `/nix/var/nix/profiles/`):

- `/run/current-system` and `/run/booted-system` (active NixOS generations)
- `/nix/var/nix/profiles/system-*-link` (historical NixOS generations)
- `/nix/var/nix/gcroots/auto/*` (symlinks created by `nix build`—the default `./result` symlink in your working directory is registered here!)
- User profiles (`~/.local/state/nix/profiles/profile` and Home Manager generations)

> [!WARNING]
> Running `nix build --no-link` creates a store path with **no GC root**. If a scheduled garbage collection runs concurrently or shortly after, your build output can be deleted before you copy or inspect it. Keep a `./result` symlink or pass `--out-link` for anything you intend to keep.

### Running Garbage Collection and Deduplication

```bash
# Preview what would be deleted without modifying the store (dry-run)
nix store gc --dry-run

# Delete unreferenced store paths (keeps all existing generations and ./result links)
nix store gc

# Remove old NixOS/profile generations first, then collect garbage
sudo nix-collect-garbage --delete-older-than 14d

# Hardlink identical files across different store paths to save disk space
sudo nix store optimise
```

On production NixOS hosts, enable automatic deduplication and scheduled GC in `configuration.nix`:

```nix
{
  nix.settings.auto-optimise-store = true;
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 14d";
  };
}
```

## Operational Failure Modes

| Failure Mode | Mechanism | Fix |
| :--- | :--- | :--- |
| **Build-tool leakage into runtime closure** | A C header, `.pc` file, or hardcoded `CFLAGS` embeds `/nix/store/<hash>-gcc` into a binary or script | Inspect with `nix why-depends`, strip references or set `disallowedReferences = [ gcc ];` in the derivation |
| **Corrupted store path after power loss** | Files in `/nix/store` fail NAR hash verification | Run `sudo nix store repair <path>` (or `--all`) to re-fetch from substituters |
| **`./result` deleted from project dir, path still retained** | Symlink in `/nix/var/nix/gcroots/auto/` still points to moved/orphaned symlink or another profile | Check `nix-store --gc --print-roots` to locate unexpected GC roots |
| **Binary cache miss on custom flake** | Modifying an input or overlay changes the input hash, forcing local source builds | Push CI outputs to a private cache (Attic, Harmonia, or S3) and sign with `nix store sign` |

## Store path hashes and references

A store path is not simply a hash of the final file contents. For common input-addressed derivations, its identity depends on the derivation and its declared inputs; content-addressed derivations use a different identity model and have their own constraints. The references recorded by Nix also determine which other store paths a closure needs at runtime. When investigating an unexpected rebuild or a large closure, inspect the derivation inputs and store references instead of assuming that matching output bytes imply matching paths. References: [what a Nix store path encodes](https://fzakaria.com/2025/03/28/what-s-in-a-nix-store-path) and [the intensional store model](https://fzakaria.com/2025/03/08/demystifying-nix-s-intensional-model).
