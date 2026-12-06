---
title: Binary caches
---

# Binary caches

Because Nix derives every `/nix/store/<hash>-<name>` path deterministically from its build inputs, any machine that trusts a build server can download the pre-built output instead of compiling from source. A binary cache is an HTTP or S3-compatible server that stores compressed Nix Archive (NAR) payloads alongside signed `.narinfo` metadata files.

## How substitution and `.narinfo` verification work

Before building a derivation locally, `nix-daemon` computes the expected output store path `/nix/store/<hash>-<name>` and queries each configured substituter in priority order for `<hash>.narinfo`.

A `.narinfo` file is plain text describing the store object, its runtime closure, and its cryptographic signature:

```text
StorePath: /nix/store/3x9a...-ripgrep-14.1.1
URL: nar/1k8p...nar.zst
Compression: zstd
FileHash: sha256:0m4w...
FileSize: 1843290
NarHash: sha256:1q7z...
NarSize: 5492736
References: 2b7c...-glibc-2.40-66 3x9a...-ripgrep-14.1.1
Deriver: 9f1d...-ripgrep-14.1.1.drv
Sig: cache.nixos.org-1:Yt8x...==
```

The substitution workflow follows four steps:

1. **Metadata fetch**: Nix downloads `<hash>.narinfo` and checks `nix-cache-info` (`StoreDir: /nix/store`, `WantMassQuery: 1`, `Priority: 40`).
2. **Signature verification**: When `require-sigs = true` (the default), Nix verifies at least one `Sig:` line against `trusted-public-keys`.
3. **Recursive closure resolution**: Nix reads `References:` and repeats the `.narinfo` lookup for every runtime dependency not already in `/nix/store`.
4. **Streaming unpack**: Nix downloads the compressed `URL`, verifies `FileHash`, decompresses the NAR stream, verifies `NarHash`, and registers the path in the local SQLite store database.

### Generating keys and signing paths

Create an Ed25519 keypair for a private or team cache and sign store paths before uploading:

```bash
# Generate a signing keypair
nix key generate-secret --key-name cache.example.internal-1 > cache-priv-key.pem
nix key convert-secret-to-public < cache-priv-key.pem > cache-pub-key.pem

# Sign a built closure in place
nix store sign --recursive --key-file ./cache-priv-key.pem ./result

# Copy signed paths to an S3 binary cache
nix copy --to 's3://my-nix-cache?region=us-east-1' ./result
```

> [!WARNING]
> Never grant `trusted-users` membership lightly or add untrusted public keys to `trusted-public-keys`. Any user or cache trusted by `nix-daemon` can substitute arbitrary binaries into `/nix/store`, including setuid wrappers or modified system libraries.

## Client configuration in NixOS and flakes

Configure substituters declaratively on NixOS hosts so `nix-daemon` uses both `cache.nixos.org` and your internal cache:

```nix
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.example.internal"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.example.internal-1:AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdef="
    ];

    # Fall back to local/remote builds if a substituter is unreachable
    fallback = true;
    connect-timeout = 5;

    # Reduce negative cache TTL when CI pushes artifacts concurrently
    narinfo-cache-negative-ttl = 60;
  };
}
```

Flake authors sometimes embed `nixConfig.extra-substituters` and `nixConfig.extra-trusted-public-keys` in `flake.nix`. Non-trusted users are prompted to accept these settings interactively only if `accept-flake-config` is enabled or `--accept-flake-config` is passed; in automated CI or multi-user servers, configure substituters system-wide via `nix.settings` rather than relying on per-flake prompts.

## Self-hosting binary caches in 2025-2026

Choosing a cache server depends on whether you serve directly from a builder's `/nix/store` or push artifacts from ephemeral CI runners to object storage.

| Solution | Storage backend | Deduplication | Best fit |
| :--- | :--- | :--- | :--- |
| **Harmonia** | Local `/nix/store` | Store-path level | Dedicated NixOS builder serving LAN/fleet directly |
| **Attic** | S3 or local filesystem | Content-defined chunking | Multi-tenant CI runners pushing to shared object storage |
| **S3 (`s3://`)** | AWS S3 / MinIO / R2 | Store-path level | Serverless static cache with IAM credentials |
| **ncps** | Local disk proxy | Upstream NAR mirror | Air-gapped or bandwidth-constrained LAN caching `cache.nixos.org` |

### Harmonia on NixOS

Harmonia is a Rust HTTP binary cache server that streams NARs directly from `/nix/store` without duplicating files onto a separate disk cache. It integrates natively with NixOS:

```nix
{
  services.harmonia = {
    enable = true;
    signKeyPaths = [ "/var/lib/harmonia/cache-priv-key.pem" ];
    settings = {
      bind = "127.0.0.1:5000";
      priority = 30;
    };
  };

  services.nginx = {
    enable = true;
    virtualHosts."cache.example.internal" = {
      enableACME = true;
      forceSSL = true;
      locations."/" = {
        proxyPass = "http://127.0.0.1:5000";
      };
    };
  };
}
```

Because Harmonia serves paths currently present in `/nix/store`, coordinate garbage collection on the Harmonia host by keeping outputs (`nix.settings.keep-outputs = true`) or registering GC roots for active deployments. For a complete end-to-end lab setup, see [06-lab-h1-remote-builder-and-harmonia-cache.md](../14-production-labs/06-lab-h1-remote-builder-and-harmonia-cache.md).

### Attic for chunked CI caches

Attic (`atticd` + `attic` CLI) splits NARs into content-defined chunks before storing them in S3 or local disk. When a flake update rebuilds a 500 MB package with only a small patch, Attic deduplicates unchanged chunks across versions and supports scoped JWT tokens per CI repository:

```bash
# Push a built derivation to an Attic cache from CI
attic login prod https://attic.example.internal "$ATTIC_TOKEN"
attic push prod:main ./result
```

## Signing, GC, and cache eviction

- **Post-build hooks vs explicit CI push**: `nix.settings.post-build-hook` runs synchronously after every derivation build on a builder, which can stall builds if the upload target is slow. In CI pipelines, prefer building first and running `nix copy --to` (or `attic push`) as a separate step.
- **Garbage collection on cache servers**: If a builder runs `nix-collect-garbage -d`, Harmonia immediately returns `404` for deleted store paths. Pin release closures with `nix build --out-link /nix/var/nix/gcroots/per-user/root/release-X` and prune old roots on a schedule.

## Failure modes and troubleshooting

- **Negative `.narinfo` cache poisoning**: By default, Nix caches `404` responses from substituters in `~/.cache/nix/binary-cache-v6.sqlite` for 3600 seconds (`narinfo-cache-negative-ttl`). If you evaluate a flake before CI finishes uploading to the cache, your machine will ignore the cache for an hour. Clear the local cache or pass `--option narinfo-cache-negative-ttl 0`:

```bash
nix build .#my-package --option narinfo-cache-negative-ttl 0
```

- **Untrusted substituter ignored**: When `nix` prints `warning: ignoring untrusted substituter`, the user invoking `nix` is not in `trusted-users` and the URL is not in `nix.settings.substituters`. Add the cache to `/etc/nix/nix.conf` (via `nix.settings.substituters`) instead of adding every developer to `trusted-users`.
- **Corrupted local store path**: If a disk error or interrupted transfer corrupts `/nix/store`, verify and repair from upstream caches:

```bash
nix store verify --all
sudo nix-store --verify --check-contents --repair
```

Related remote execution patterns are covered in [10-remote-builders.md](10-remote-builders.md).

## Compare independent build results

A signed binary cache proves that an output was authorized by a key trusted by the client; it does not by itself prove that the output matches an independent rebuild of the same inputs. Distributed reproducibility systems such as Trustix aim to compare build results from multiple providers and identify disagreement. This is a stronger and more demanding trust model than a conventional cache, and requires independent builders, compatible build conditions, and a policy for handling mismatches. Treat it as an architectural concept and check the project's current maturity before deploying it: [Trustix](https://github.com/nix-community/trustix).
