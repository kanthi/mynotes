---
title: Fetchers and fixed-output derivations
---

# Fetchers and fixed-output derivations

Standard Nix derivations execute inside a network-isolated sandbox: no DNS resolution, no loopback sockets to host proxies, and no outbound TCP connections. Without that restriction, a build could pull mutable bytes from the internet and produce different outputs for identical inputs.

**Fixed-Output Derivations (FODs)** are the controlled escape hatch. A derivation that declares an expected cryptographic hash of its output is permitted to access the network during its build, because Nix verifies the resulting bytes against that hash before registering the output in `/nix/store`. If the bytes differ by a single bit, the build fails.

## How fixed-output derivations work

A normal derivation's store path hash is computed from its inputs (build script, dependencies, environment variables). An FOD's store path hash is computed differently: it depends **only** on `name`, `outputHash`, `outputHashAlgo`, and `outputHashMode`.

```text
Normal derivation:
  store path = hash(inputs + builder + env + name)

Fixed-Output Derivation (FOD):
  store path = hash("fixed:out:" + outputHashAlgo + ":" + outputHashMode + ":" + outputHash + ":" + name)
```

Because the store path depends only on the output hash and name, two different fetchers (or two different mirror URLs) that produce the exact same bytes yield the exact same `/nix/store/...` path. Downstream derivations never rebuild when you switch mirrors or update a URL, as long as the content hash stays identical.

### Output hash modes: `flat` vs `recursive`

Nix supports two `outputHashMode` values:

| Mode | What Nix hashes | Typical use case |
| :--- | :--- | :--- |
| `"flat"` | Raw bytes of a single regular file | `fetchurl` downloading a `.tar.gz`, `.whl`, or binary |
| `"recursive"` | NAR (Nix Archive) serialization of a file or directory tree (contents, executable bit, symlinks; no timestamps or owners) | `fetchFromGitHub`, `fetchzip`, `fetchgit`, vendored dependency trees |

> [!IMPORTANT]
> A `"flat"` hash of a tarball is **not** equal to a `"recursive"` hash of the unpacked tarball, nor is it equal to a `"recursive"` hash of the single file. Changing `outputHashMode` changes the store path and invalidates the hash.

### Raw `builtins.derivation` FOD example

In practice you use nixpkgs fetchers, which wrap `stdenvNoCC.mkDerivation` with FOD attributes. Under the hood, every fetcher sets these four attributes:

```nix
{ pkgs ? import <nixpkgs> {} }:

pkgs.stdenvNoCC.mkDerivation {
  name = "example-data.json";
  builder = pkgs.writeShellScript "fetch-data" ''
    ${pkgs.curl}/bin/curl -fsSL https://example.com/data.json -o "$out"
  '';

  outputHashAlgo = "sha256";
  outputHashMode = "flat";
  outputHash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
}
```

## Core nixpkgs fetchers

Most packaging work uses a small set of standard fetchers from `pkgs`.

| Fetcher | Underlying mechanism | `outputHashMode` | When to use |
| :--- | :--- | :--- | :--- |
| `fetchurl` | `curl` with mirror fallback | `"flat"` | Single files, release tarballs, patches, wheels |
| `fetchzip` | `fetchurl` + unpack + `stripRoot` | `"recursive"` | Archives (`.zip`, `.tar.*`) that you want unpacked as a directory |
| `fetchFromGitHub` | GitHub archive tarball + unpack | `"recursive"` | GitHub repositories at a specific tag or commit |
| `fetchFromGitLab` | GitLab archive tarball + unpack | `"recursive"` | GitLab repositories (including self-hosted instances) |
| `fetchgit` | `git clone` + checkout | `"recursive"` | Repositories needing `fetchSubmodules = true`, `leaveDotGit = true`, or `sparseCheckout` |
| `fetchCrate` | crates.io tarball | `"flat"` (or unpacked via `fetchCargoVendor`) | Individual Rust crates |

### `fetchurl` for release tarballs and single files

`fetchurl` downloads a single file and leaves it compressed or intact. `stdenv.mkDerivation` automatically unpacks `.tar.gz`, `.tar.xz`, `.tar.zst`, and `.zip` archives during `unpackPhase`.

```nix
src = pkgs.fetchurl {
  url = "https://ftp.gnu.org/gnu/hello/hello-2.12.1.tar.gz";
  hash = "sha256-jZkUKv2SV28wsM18tCqNxoCZmLxdYH2Idh9RLgH2yJE=";
};
```

For mirrors or fallback URLs, pass `urls = [ ... ];` instead of `url`.

### `fetchFromGitHub` for source repositories

`fetchFromGitHub` fetches a tarball archive from GitHub and unpacks it into `$out` as a directory (`outputHashMode = "recursive"`).

```nix
src = pkgs.fetchFromGitHub {
  owner = "BurntSushi";
  repo = "ripgrep";
  tag = "14.1.1";
  hash = "sha256-uJ2W2mN1w7F0G7q9b4pX5s+L6K0y9H8xN3mR2tZ1vY0=";
};
```

In modern nixpkgs (25.05/26.05), `tag = "14.1.1"` is preferred over `rev = "refs/tags/14.1.1"` or `rev = version` when fetching a tagged release, because `tag` unambiguously targets `refs/tags/<tag>` rather than a branch of the same name. Use `rev` for full 40-character commit SHAs.

> [!NOTE]
> `fetchFromGitHub` relies on GitHub's archive endpoint, which strips `.git` metadata. If the build system runs `git describe` or inspects submodules, either patch out the git invocation or pass `fetchSubmodules = true` (which switches `fetchFromGitHub` to `fetchgit` under the hood) or `leaveDotGit = true` with `fetchgit`.

### `fetchzip` and `stripRoot`

`fetchzip` downloads an archive and unpacks it. By default (`stripRoot = true`), if the archive contains a single top-level directory, `fetchzip` strips that directory so `$out` contains its contents directly. If an archive has multiple top-level files (a "tarbomb") or you want to keep the top-level directory, set `stripRoot = false`.

```nix
src = pkgs.fetchzip {
  url = "https://example.com/assets-v1.2.zip";
  stripRoot = false;
  hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
};
```

## SRI hashes and the prefetch workflow

Modern nixpkgs uses **Subresource Integrity (SRI)** hashes in the `hash` attribute (for example, `sha256-...=` or `sha512-...=`). Legacy attributes like `sha256 = "0abc..."` (Nix base32) are deprecated in new packages.

### Computing hashes without guessing

Use `nix store prefetch-file` (for single files or unpacked archives) or `nurl` (which generates full fetcher expressions from a URL):

```bash
# Single file (flat mode, equivalent to fetchurl)
nix store prefetch-file --json https://ftp.gnu.org/gnu/hello/hello-2.12.1.tar.gz

# Unpacked archive (recursive NAR mode, equivalent to fetchzip / fetchFromGitHub)
nix store prefetch-file --unpack --json https://github.com/BurntSushi/ripgrep/archive/refs/tags/14.1.1.tar.gz

# Generate a complete nixpkgs fetcher call with nurl
nix run nixpkgs#nurl -- https://github.com/BurntSushi/ripgrep 14.1.1
```

### The `lib.fakeHash` workflow

When editing a Nix file directly, set `hash = lib.fakeHash;` (a valid zeroed SRI SHA-256 placeholder) and run `nix build`:

```text
error: hash mismatch in fixed-output derivation '/nix/store/...-source.drv':
         specified: sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
            got:    sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=
```

Copy the `got:` value back into `hash`.

> [!WARNING]
> Never use `lib.fakeHash` in committed code, and never copy a hash from an error message without verifying that you actually fetched from the intended upstream tag or commit.

## Flake inputs vs derivation fetchers

A flake can fetch non-flake repositories at evaluation time using `flake = false`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    my-tool-src = {
      url = "github:example/my-tool/v1.4.0";
      flake = false;
    };
  };

  outputs = { nixpkgs, my-tool-src, ... }: {
    packages.x86_64-linux.default =
      let pkgs = nixpkgs.legacyPackages.x86_64-linux; in
      pkgs.stdenv.mkDerivation {
        pname = "my-tool";
        version = "1.4.0";
        src = my-tool-src;
      };
  };
}
```

Choose between flake inputs and derivation fetchers based on how the package is consumed:

| Criterion | Flake input (`flake = false`) | Derivation fetcher (`fetchFromGitHub` / `fetchurl`) |
| :--- | :--- | :--- |
| When fetched | Evaluation time (writes to `flake.lock`) | Build time (only if the derivation is actually built) |
| Update ergonomics | `nix flake update my-tool-src` | Edit `version`/`rev` and `hash` (or run `nix-update`) |
| Upstreamable to nixpkgs | No (nixpkgs packages must be self-contained) | Yes |
| Evaluation cost | Downloads every input on `nix flake check` / evaluation | Lazy; skipped when unused or substituted from cache |

For packages you intend to maintain inside a nixpkgs-style `pkgs/by-name` tree or share via `callPackage`, keep `src` as a derivation fetcher inside `package.nix`. Reserve `flake = false` inputs for repository-level sources you want tracked by `flake.lock` and updated via `nix flake update`.

## Failure modes and supply-chain traps

### Floating references (`main`, `latest`, mutable tarballs)

Never pass a branch name (`rev = "main"`) or a mutable URL (`latest.tar.gz`) to a fetcher. Even though the FOD hash prevents silent corruption on a machine that already has the old store path cached, any fresh build or CI runner without that store path in its cache will fail with a hash mismatch as soon as upstream pushes a new commit. Always pin an immutable 40-character commit SHA or an annotated/signed release tag.

### GitHub archive hash drift

GitHub generates source tarballs dynamically with `git archive`. Occasionally, changes to GitHub's gzip/tar configuration or `.gitattributes` (`export-subst`) alter the tarball bytes, though `fetchFromGitHub` unpacks the tarball before hashing (`outputHashMode = "recursive"`), which insulates you from gzip header changes. If an upstream repo uses `export-subst` or LFS, prefer `fetchgit` or a signed release tarball via `fetchurl`.

### TLS certificates and corporate proxies

Because FODs run inside the Nix daemon's build environment rather than your user shell, environment variables like `HTTPS_PROXY` or `SSL_CERT_FILE` in your interactive shell do not apply unless configured on `nix-daemon` (for example via `nix.settings` or systemd drop-ins on NixOS). If `curl` inside `fetchurl` fails with `SSL certificate problem` or connection timeouts, inspect the daemon's environment and proxy configuration rather than modifying the derivation.

### Unintended `fetchzip` unpacking

If you pass a `.tar.gz` to `fetchzip`, `fetchzip` unpacks it into `$out`. If your build script expects `$src` to be a compressed tarball (for example, a prebuilt binary archive or `.deb` passed to `dpkg-deb`), use `fetchurl` instead.

## Cross-references

- Build phase ordering and `unpackPhase` behavior: [stdenv and build phases](01-stdenv-phases.md)
- Language-specific FODs for Rust and Go: [Language ecosystems (part A)](03-language-ecosystems-a.md)
- Overriding `src` and hashes cleanly: [Patching and overrides](05-patching-overrides.md)
