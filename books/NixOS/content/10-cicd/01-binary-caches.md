---
title: Setting Up Binary Caches
---

# Setting Up Binary Caches

Building NixOS derivations from source on every CI runner or target host wastes CPU cycles and turns routine deployments into multi-hour builds. A Nix binary cache (substituter) stores prebuilt `/nix/store` paths indexed by their output hash so any client can verify cryptographic signatures and download artifacts instead of compiling them.

## How a Nix binary cache works

Every store path `/nix/store/<hash>-<name>` can be exported into two components:

1. **`.narinfo` metadata file** (`/<hash>.narinfo`): Plaintext key-value file containing the full `StorePath`, compression type (`zstd`, `xz`), compressed/uncompressed sizes, `References` (runtime closure), `Deriver`, and one or more ed25519 `Sig:` lines.
2. **NAR archive** (`/nar/<narhash>.nar.zst`): A deterministic, permission-normalized Nix Archive of the store path's files and symlinks.
3. **`/nix-cache-info`**: A small root metadata file declaring `StoreDir: /nix/store`, `WantMassQuery: 1`, and `Priority: 40` (lower numbers are queried first; `cache.nixos.org` uses priority `40`).

When Nix evaluates a derivation and needs `/nix/store/<hash>-<name>`, it queries configured `substituters` in priority order:

```text
Client                    Binary Cache (Priority 30)          cache.nixos.org (Priority 40)
  │                                  │                                   │
  ├── GET /<hash>.narinfo ──────────►│                                   │
  │◄─ 404 Not Found ─────────────────┤                                   │
  ├── GET /<hash>.narinfo ──────────────────────────────────────────────►│
  │◄─ 200 OK (Sig + NAR URL) ────────────────────────────────────────────┤
  ├── Verify Sig against trusted-public-keys                             │
  ├── GET /nar/<narhash>.nar.zst ───────────────────────────────────────►│
  └── Unpack into /nix/store                                             │
```

> [!IMPORTANT]
> Nix verifies signatures **before** unpacking a NAR into `/nix/store`. A cache listed in `substituters` is ignored unless at least one of its `Sig:` headers matches a key in `trusted-public-keys` (or the derivation is content-addressed with a matching hash).

## Signing keys and trust boundaries

Generate an ed25519 keypair for your organization or homelab cache:

```bash
# Generate secret and public keys
nix key generate-secret --key-name cache.example.internal-1 > cache-priv-key.pem
nix key convert-secret-to-public < cache-priv-key.pem > cache-pub-key.pem

# Display the public key string for nix.conf
cat cache-pub-key.pem
# Example output: cache.example.internal-1:9xK3...==
```

Keep `cache-priv-key.pem` strictly on your signing host or CI secret store—never commit it to git. Distribute only the public key string in your NixOS configuration:

```nix
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.example.internal"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "cache.example.internal-1:9xK3...=="
    ];
  };
}
```

### Understanding `trusted-users` vs `trusted-substituters`

- **`trusted-public-keys`**: Any user on the machine can substitute paths signed by these keys.
- **`trusted-substituters`**: Non-root users can pass `--option extra-substituters <url>` only if the URL is listed here; paths still require a signature in `trusted-public-keys`.
- **`trusted-users`**: Grants full control over `nix-daemon` store imports, including adding arbitrary `substituters` and `trusted-public-keys` per command.

> [!CAUTION]
> Adding a user to `nix.settings.trusted-users` is equivalent to granting passwordless `root` access: a trusted user can substitute a tampered `/nix/store` binary signed by an arbitrary key and trick root-owned services or `sudo` into executing it. Keep `trusted-users` limited to `root` and dedicated deployment/CI accounts.

## Choosing a cache backend

| Backend | Architecture | Storage | Best for |
| :--- | :--- | :--- | :--- |
| **Attic** | Rust server + CLI (`attic push`) | Local disk or S3 + PostgreSQL/SQLite | Multi-tenant teams, CI deduplication (chunked NARs), token auth |
| **Harmonia** | Rust HTTP daemon serving local `/nix/store` | Host's own `/nix/store` | Zero-copy cache on a dedicated builder or homelab node |
| **S3 (`s3://`)** | Native Nix store URI (`nix copy --to s3://...`) | Any S3-compatible bucket | Serverless static cache with IAM credentials |
| **Cachix** | Managed SaaS + `cachix` CLI | Managed | Zero-ops GitHub/GitLab CI caching for open-source or paid teams |

## Deploying Harmonia on NixOS

Harmonia is the simplest self-hosted binary cache when you already run a NixOS build machine. It reads directly from `/nix/store` and signs `.narinfo` responses on the fly without duplicating store paths into a separate directory.

```nix
{ config, ... }:
{
  services.harmonia = {
    enable = true;
    signKeyPaths = [ config.sops.secrets."harmonia/signing-key".path ];
    settings = {
      bind = "127.0.0.1:5000";
      priority = 30;
    };
  };

  services.caddy = {
    enable = true;
    virtualHosts."cache.example.internal".extraConfig = ''
      reverse_proxy 127.0.0.1:5000
    '';
  };

  networking.firewall.allowedTCPPorts = [ 80 443 ];
}
```

Verify the cache endpoint immediately after deploying:

```bash
curl -fsS https://cache.example.internal/nix-cache-info
```

Expected output:

```text
StoreDir: /nix/store
WantMassQuery: 1
Priority: 30
```

> [!TIP]
> On a Harmonia host, prevent `nix-collect-garbage` from deleting paths that clients still depend on by configuring `nix.gc.options = "--delete-older-than 30d"` or pinning active CI closures with `nix build --out-link /var/lib/ci-gcroots/...`.

## Deploying Attic for CI and chunked storage

Attic excels when multiple CI runners push build outputs to an object store. Unlike Harmonia, Attic splits NARs into content-defined chunks, deduplicating shared files across rebuilds and supporting per-cache JWT tokens.

On the server side, NixOS provides `services.atticd`:

```nix
{ config, ... }:
{
  services.atticd = {
    enable = true;
    environmentFile = config.sops.secrets."attic/env".path; # ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64
    settings = {
      listen = "127.0.0.1:8080";
      api-endpoint = "https://attic.example.internal/";
      database.url = "postgres:///atticd?host=/run/postgresql";
      storage = {
        type = "s3";
        region = "us-east-1";
        bucket = "nix-attic-cache";
        endpoint = "https://s3.example.internal";
      };
      chunking = {
        nar-size-threshold = 65536; # 64 KiB
        min-size = 16384;
        avg-size = 65536;
        max-size = 262144;
      };
    };
  };
}
```

From a developer workstation or CI job, log in and push a closure:

```bash
attic login prod https://attic.example.internal "$ATTIC_TOKEN"
attic push prod:main ./result
```

## Pushing directly to S3 without a daemon

If you want zero running cache servers, Nix supports S3 buckets natively as binary cache URIs. Upload a closure from any authorized machine:

```bash
# Sign locally and copy the full runtime closure to S3
nix store sign --recursive --key-file ./cache-priv-key.pem ./result
nix copy --to "s3://my-nix-cache?region=us-east-1&compression=zstd" ./result
```

Clients can read from `s3://my-nix-cache?region=us-east-1` if they have AWS credentials, or over HTTPS if the bucket is fronted by CloudFront/Caddy.

## Common failure modes

| Failure mode | Symptom | Fix |
| :--- | :--- | :--- |
| **Missing signature** | `path '/nix/store/...' is not valid` or silent fallback to building locally | Verify `nix store sign` ran or Harmonia/Attic has `signKeyPaths` configured, and public key matches `trusted-public-keys` |
| **Negative caching after upload** | Client still says path is missing right after CI pushed it | Nix caches 404 `.narinfo` responses for `narinfo-cache-negative-ttl` (default `3600`s); pass `--narinfo-cache-negative-ttl 0` on immediate retries |
| **GC race on Harmonia** | Client gets `404` on `/nar/...` after receiving `200` on `.narinfo` | Keep GC roots for recent builds or set `--delete-older-than` longer than max client build duration |
| **Unauthenticated push error** | `401 Unauthorized` on `attic push` | Regenerate scoped JWT with `atticadm make-token --sub ci --push main` |

Once a binary cache is online, wire it into automated pipelines starting with [GitHub Actions with Nix](02-github-actions-with-nix.md).
