---
title: Content-Addressed Nix Internals
---

# Content-Addressed Nix Internals

Standard Nix derivations are **input-addressed**: the output store path `/nix/store/<hash>-<name>` is computed deterministically from the derivation ATerm graph (inputs, builder executable, environment variables, system architecture, and output names) *before* the build runs. While input-addressing guarantees a unique location for every build recipe, it suffers from cascading rebuilds: changing a comment in a C header, bumping a whitespace-only patch, or altering a build-script flag changes the input hash of that derivation, which changes the input hash of every downstream consumer, forcing the entire dependency tree to rebuild even when intermediate binaries are bit-for-bit identical.

**Content-addressed (CA) derivations** (`ca-derivations`) invert this relationship for build outputs. Instead of naming the output path after the *recipe*, Nix names the output path after the *content* produced by the build, enabling **early cutoff**: if a rebuilt dependency produces the exact same output bytes and references, downstream builds skip execution and reuse their cached results.

## Input-Addressed vs. Content-Addressed Store Paths

To understand what `ca-derivations` changes in the Nix store model, compare the three addressing modes supported by Nix:

| Addressing Mode | When Hash Is Known | Hash Input | Early Cutoff |
| :--- | :--- | :--- | :--- |
| **Input-Addressed (IA)** | Before build (eval/instantiation) | `.drv` ATerm graph (`hashDerivationModulo`) | No |
| **Fixed-Output (FOD)** | Before build (declared by author) | `outputHash`, `outputHashAlgo`, `outputHashMode` | Yes (at the FOD boundary) |
| **Floating Content-Addressed (CA)** | After build completes | Output NAR serialization + self/closure references | Yes (across the entire CA graph) |

In a classic input-addressed derivation, the store path hash is fixed in the `.drv` file itself. You can run `nix path-info` or inspect `nix derivation show` before building and already know the exact `/nix/store/...` path it will occupy.

In a **floating CA derivation**, the `.drv` file contains a **placeholder** string (a hash of the derivation name and output name) wherever the output path is referenced. Only after the builder finishes inside the sandbox does `nix-daemon` serialize the output into a NAR, compute its cryptographic hash (with any self-references normalized), derive the final `/nix/store/<ca-hash>-<name>` path, and rewrite any occurrences of the placeholder inside the output to the final store path.

> [!NOTE]
> Fixed-output derivations (`fetchurl`, `fetchFromGitHub`, `buildGoModule` vendor tarballs) are already content-addressed, but their hash must be known ahead of time. Floating CA derivations remove the requirement to know the output hash in advance.

## The Realisation Graph and `DrvOutput` Mapping

Because a floating CA derivation's output path is not known at evaluation time, Nix needs a lookup table that maps a build recipe to the content-addressed path it produced. Nix calls this mapping a **realisation**.

### Anatomy of a `DrvOutput` and `Realisation`

A `DrvOutput` key has the form:

```text
<drv-hash-modulo>!<outputName>
```

For example:

```text
sha256:6b2a9d4f7e1c...!out
```

Where `<drv-hash-modulo>` is the SHA-256 hash of the `.drv` file *modulo* its floating CA inputs. Specifically, when computing `hashDerivationModulo` for a derivation that depends on a floating CA input `dep`:

1. Nix first resolves `dep` to its `Realisation` (either by checking the local database, querying a binary cache, or building `dep`).
2. Nix substitutes `dep`'s actual content-addressed output path into the downstream `.drv` graph before hashing the downstream `.drv`.
3. If `dep` was rebuilt due to an irrelevant source comment change and produced the **same** content-addressed output path, the downstream `.drv` hashes to the **exact same** `<drv-hash-modulo>` as before.
4. Nix finds the existing `Realisation` for that downstream `DrvOutput` in the store database or binary cache and stops rebuilding—achieving **early cutoff**.

Each `Realisation` record stores:

```json
{
  "id": "sha256:6b2a9d4f7e1c...!out",
  "outPath": "/nix/store/9x8y7z...-my-lib",
  "dependentRealisations": {
    "sha256:11223344...!out": "/nix/store/abc123...-my-dep"
  },
  "signatures": [
    "cache.example.org-1:base64signature..."
  ]
}
```

Locally, Nix persists these mappings in the `Realisations` table of `/nix/store/var/nix/db/db.sqlite` alongside `ValidPaths` and `Refs`.

### Self-References and Placeholder Rewriting

When a compiler embeds `$out` into an ELF `RPATH`, a wrapper script, or a pkg-config `.pc` file, it cannot know the final CA hash during compilation because the hash depends on the compiled output itself. Nix solves this circularity with **self-reference rewriting**:

1. During the build, `$out` is set to a deterministic placeholder path (e.g., `/1rz4g4znpzjwh1xymhjpm42vipw92pr73vdgl6xs1hycac8kf2n9`).
2. After the builder exits, Nix scans the output directory for occurrences of that placeholder.
3. Nix replaces every occurrence of the placeholder with a fixed-length dummy string (`0000...` or zeroed hash) before computing the NAR hash, giving the canonical content hash.
4. Nix computes the final `/nix/store/<ca-hash>-<name>` path, writes the output there, and replaces the placeholder occurrences with `<ca-hash>`.
5. Self-references are recorded in the store path's reference list (`Refs`), excluding the self-hash from the content hash calculation so the hash remains verifiable.

## Enabling and Testing CA Derivations

CA derivations remain gated behind experimental features in Nix 2.24–2.3x. You can enable them per-command or system-wide in `/etc/nix/nix.conf` (or via `nix.settings` on NixOS):

```nix
# /etc/nixos/configuration.nix
{
  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
    "ca-derivations"
  ];
}
```

### Writing and Building a Floating CA Derivation

Any derivation can opt into floating content-addressing by setting `__contentAddressed = true` alongside `outputHashMode` and `outputHashAlgo` (without specifying `outputHash`):

```nix
# ca-demo.nix
{ pkgs ? import <nixpkgs> {} }:

pkgs.stdenv.mkDerivation {
  pname = "ca-greeter";
  version = "1.0.0";

  __contentAddressed = true;
  outputHashMode = "recursive";
  outputHashAlgo = "sha256";

  dontUnpack = true;
  buildPhase = ''
    mkdir -p $out/bin
    cat > $out/bin/greet <<EOF
    #!${pkgs.runtimeShell}
    echo "hello from ca store"
    EOF
    chmod +x $out/bin/greet
  '';
}
```

Build the derivation and inspect both its store path and realisation metadata:

```bash
nix build --extra-experimental-features "nix-command ca-derivations" -f ca-demo.nix
nix path-info --json ./result
```

The `path-info` output reports `"ca": "text:sha256:..."` or `"ca": "fixed:r:sha256:..."` instead of `"ca": null`. Now modify a harmless build-time variable in `ca-demo.nix` (for example, `UNUSED_FLAG = "1";`) and rebuild:

```bash
nix build --extra-experimental-features "nix-command ca-derivations" -f ca-demo.nix
```

Although the `.drv` path changes, the resulting `./result` symlink resolves to the **identical** `/nix/store/...-ca-greeter-1.0.0` path, and any downstream CA derivation depending on `ca-greeter` hits its cached realisation immediately.

### Inspecting Local Realisations

You can query the local SQLite realisation table directly (read-only) to observe how Nix tracks `DrvOutput` mappings:

```bash
sqlite3 -readonly /nix/store/var/nix/db/db.sqlite \
  "SELECT drvPath, outputName, outputPath FROM Realisations LIMIT 10;"
```

## Early Cutoff in CI/CD and Binary Caches

For early cutoff to work across a CI fleet or developer laptops, the binary cache must serve **realisations** in addition to `.narinfo` and `.nar` files.

### Binary Cache Layout and Trust Model

A CA-capable binary cache (such as Harmonia, Attic, or an S3 bucket populated by `nix copy`) exposes a `realisations/` prefix alongside `nar/` and `<hash>.narinfo`:

```text
https://cache.example.org/
  ├── <narhash>.narinfo
  ├── nar/<compressed>.nar.zst
  └── realisations/
      └── sha256:<drv-hash-modulo>!<outputName>.doi
```

> [!WARNING]
> Content-addressing verifies *integrity* (that the bytes match the hash in the store path), **not** *provenance* (that those bytes were actually produced by the claimed derivation). A malicious cache could publish a `.doi` mapping your `openssl` derivation to a backdoored store path whose content hash matches its own tampered NAR.

Because of this provenance gap, Nix requires **cryptographic signatures** on `.doi` realisations from a trusted key in `nix.settings.trusted-public-keys`, using the exact same `secret-key-files` / `trusted-public-keys` mechanism as `.narinfo` files. Without a valid signature (or `trusted-substituters` override), Nix rejects the remote realisation and builds locally.

### Selective CA Adoption in Production

Evaluating all of Nixpkgs with `config.contentAddressedByDefault = true` breaks compatibility with `cache.nixos.org` (which serves input-addressed paths by default) and exposes edge-case build failures in packages that embed store paths in non-standard ways. In 2025–2026 production pipelines, the highest-ROI pattern is **selective CA**:

- Keep base toolchains (`stdenv`, `glibc`, `python3`, `rustc`) input-addressed so they hit `cache.nixos.org`.
- Enable `__contentAddressed = true` on **internal mid-tier libraries, protobuf/schema generators, and frontend asset bundles** where frequent upstream metadata or comment edits otherwise trigger expensive downstream rebuilds.

## Failure Modes and Production Gotchas

### Non-Determinism Defeats Early Cutoff

If a CA derivation embeds timestamps (`__DATE__`, `SOURCE_DATE_EPOCH` unset), random UUIDs, filesystem `readdir()` ordering, or profile-guided optimization counters, every build produces a slightly different NAR hash. Instead of triggering early cutoff, each build creates a brand-new store path and a new `.doi` entry, bloating both the binary cache and the local SQLite `Realisations` table.

Verify determinism before enabling `__contentAddressed = true` on any package:

```bash
nix build --rebuild .#my-ca-pkg
```

If `--rebuild` fails with a hash mismatch, use `diffoscope` against the two outputs to isolate the non-deterministic artifact (commonly `.pyc` timestamps, static archive `ar` headers, or parallel linker section ordering).

### Garbage Collection and Orphaned Realisations

Nix's garbage collector (`nix-collect-garbage`) removes unreferenced `ValidPaths` from `/nix/store` and deletes stale `Realisations` rows whose `outputPath` no longer exists in `ValidPaths`. On remote S3 caches, however, `Realisations` (`.doi` files) can outlive expired `.narinfo` entries if cache retention policies expire `.narinfo` files without pruning `realisations/`. Configure your binary cache GC (such as Attic's `atticd` retention or Harmonia/S3 lifecycle rules) to treat `.doi` files as dependent on their target `ValidPath`.

### Store Path Length and Placeholder Collisions

Because Nix replaces placeholders in-place inside binaries and scripts, the placeholder string has the exact same byte length as a Nix store hash (`32` Nix-base32 characters). Never truncate, base64-encode, or split `$out` across separate string literals in generated code during compilation; if the compiler splits or compresses the 32-character hash (for example, inside compressed debug info or Go/Rust embedded assets without matching uncompressed bytes), Nix cannot rewrite the self-reference, causing runtime `ENOENT` errors when the binary tries to read the unrewritten placeholder path.
