---
title: 'Lab P1: Declarative GitHub Runners, S3 Cache, and Canary Fleet Rollout'
---

# Lab P1: Declarative GitHub Runners, S3 Cache, and Canary Fleet Rollout

Self-hosted NixOS GitHub Actions runners eliminate the cold-cache penalty of ephemeral cloud VMs: `/nix/store` persists across jobs, `nix-daemon` is already running, and builds stream directly into an S3-compatible binary cache before triggering a canary fleet rollout.

## Declarative Ephemeral GitHub Runners on NixOS

NixOS ships `services.github-runners` as a first-class module. Running runners in **ephemeral mode** (`ephemeral = true`) guarantees that each runner executes exactly one job, deregisters itself from GitHub, wipes its working directory, and restarts cleanly—preventing cross-job state contamination while preserving the shared `/nix/store`.

```nix
# hosts/ci-runner-01/default.nix
{ config, pkgs, ... }:

{
  # Provision runner registration token or GitHub App key via sops-nix/agenix
  sops.secrets.github-runner-token = {
    sopsFile = ../../secrets/ci.yaml;
    owner = "root";
    mode = "0400";
  };

  sops.secrets.s3-cache-env = {
    sopsFile = ../../secrets/ci.yaml;
    owner = "root";
    mode = "0400";
  };

  services.github-runners.prod-nix-01 = {
    enable = true;
    url = "https://github.com/example-org/nixos-fleet";
    tokenFile = config.sops.secrets.github-runner-token.path;
    ephemeral = true;
    replace = true;
    extraLabels = [ "nixos" "x86_64-linux" "prod-deployer" ];

    extraPackages = with pkgs; [
      git
      jq
      nix-eval-jobs
      deploy-rs
      awscli2
    ];

    # Give the runner access to nix-daemon while keeping systemd isolation tight
    serviceOverrides = {
      EnvironmentFile = [ config.sops.secrets.s3-cache-env.path ];
      MemoryMax = "24G";
      TasksMax = 4096;
    };
  };

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    trusted-users = [ "root" "github-runner-prod-nix-01" ];
    min-free = 30 * 1024 * 1024 * 1024; # 30 GiB
    max-free = 80 * 1024 * 1024 * 1024; # 80 GiB
  };

  nix.gc = {
    automatic = true;
    dates = "03:00";
    options = "--delete-older-than 7d";
  };
}
```

> [!CAUTION]
> Never attach a runner with `trusted-users` or production S3 write credentials to public repositories or untrusted fork pull requests. Restrict `prod-deployer` runners to private repositories or protected `main`-branch workflows using GitHub Runner Groups.

## Configuring an S3-Compatible Binary Cache

Nix natively supports S3 and S3-compatible object stores (AWS S3, Cloudflare R2, MinIO, or Garage) as both a push destination (`nix copy --to`) and a substituter.

### Bucket Permissions and Signing

Separate read and write credentials strictly:

- **CI Runner IAM Role / Policy**: `s3:PutObject`, `s3:GetObject`, `s3:ListBucket` on `s3://fleet-nix-cache/*`, plus the private Ed25519 cache signing key (`secret-key=/var/lib/nix-cache/priv-key.pem`).
- **Fleet Nodes**: Read-only `https://cache.example.internal` (backed by CloudFront/Caddy or public/presigned S3 read) plus `trusted-public-keys` in `/etc/nix/nix.conf`.

Push built closures with Zstd compression directly from CI:

```bash
# Push a host closure to S3 and sign NARs on upload
nix copy \
  --to "s3://fleet-nix-cache?region=us-east-1&compression=zstd&parallel-compression=true&secret-key=/var/lib/nix-cache/priv-key.pem" \
  .#nixosConfigurations.edge-canary-01.config.system.build.toplevel
```

On every managed host in the fleet, add the S3/CDN endpoint as a substituter:

```nix
# modules/s3-substituter.nix
{ ... }:

{
  nix.settings = {
    substituters = [
      "https://fleet-nix-cache.s3.us-east-1.amazonaws.com"
      "https://cache.nixos.org"
    ];
    trusted-public-keys = [
      "fleet-nix-cache-1:3mK8qL9x...=="
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
    ];
  };
}
```

## Canary Fleet Rollout Pipeline

Combining the self-hosted runner, S3 cache, and `deploy-rs` produces an automated canary rollout pipeline on every merge to `main`:

```text
Push to main
   │
   ▼
[Job 1: build-and-cache]
   ├─ nix-eval-jobs + nix build all group closures
   └─ nix copy --to s3://fleet-nix-cache
   │
   ▼
[Job 2: deploy-canary]
   ├─ deploy-rs .#edge-canary-01 (Magic Rollback enabled)
   └─ Post-deploy health & SLO probe (HTTP / Prometheus)
   │
   ▼
[Job 3: deploy-production] (runs only if Job 2 passes)
   └─ Rolling deploy-rs across prod-stateless, then prod-stateful
```

```yaml
# .github/workflows/fleet-rollout.yml
name: Fleet Rollout
on:
  push:
    branches: [main]

concurrency:
  group: fleet-rollout
  cancel-in-progress: false # Never interrupt an active deployment mid-switch

jobs:
  build-and-cache:
    runs-on: [self-hosted, nixos, x86_64-linux]
    outputs:
      git_sha: ${{ github.sha }}
    steps:
      - uses: actions/checkout@v4

      - name: Build canary and production closures
        run: |
          nix build --no-link .#group-canary .#group-prod-stateless .#group-prod-stateful

      - name: Push closures to S3 binary cache
        run: |
          nix copy \
            --to "s3://fleet-nix-cache?region=us-east-1&compression=zstd&secret-key=/var/lib/nix-cache/priv-key.pem" \
            .#group-canary .#group-prod-stateless .#group-prod-stateful

  deploy-canary:
    needs: build-and-cache
    runs-on: [self-hosted, nixos, prod-deployer]
    steps:
      - uses: actions/checkout@v4

      - name: Deploy to canary host
        run: |
          deploy --skip-checks .#edge-canary-01

      - name: Verify canary build identity and health
        run: |
          sleep 15
          REMOTE_SHA=$(curl -fsSL https://canary.example.internal/build-identity.json | jq -r '.revision')
          if [ "$REMOTE_SHA" != "${{ needs.build-and-cache.outputs.git_sha }}" ]; then
            echo "Canary SHA mismatch: expected ${{ needs.build-and-cache.outputs.git_sha }}, got $REMOTE_SHA"
            exit 1
          fi

  deploy-production:
    needs: [build-and-cache, deploy-canary]
    runs-on: [self-hosted, nixos, prod-deployer]
    environment: production
    steps:
      - uses: actions/checkout@v4

      - name: Deploy production stateless nodes
        run: |
          for host in $(nix eval --json .#ciHostGroups.prod-stateless | jq -r '.[]'); do
            deploy --skip-checks ".#${host}"
          done

      - name: Deploy production stateful nodes
        run: |
          for host in $(nix eval --json .#ciHostGroups.prod-stateful | jq -r '.[]'); do
            deploy --skip-checks ".#${host}"
          done
```

> [!NOTE]
> Setting `concurrency.cancel-in-progress: false` ensures that two rapid merges to `main` serialize cleanly rather than killing `deploy-rs` mid-activation and triggering unnecessary Magic Rollbacks.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Fork PRs poison S3 cache** | Untrusted PR workflows run on a runner that holds S3 `PutObject` credentials and the signing key. | Isolate PR checks to unprivileged runners without S3 write access or signing keys; push to prod S3 only on `main`. |
| **Runner disk fills with old build artifacts** | Ephemeral runners recycle the workspace, not `/nix/store`, causing unbounded store growth. | Combine `nix.gc.automatic = true` with `min-free` / `max-free` triggers in `nix.settings`. |
| **S3 bucket grows indefinitely** | `nix copy` uploads new `.nar` objects on every commit, but `nix-collect-garbage` on runners does not prune S3. | Configure S3 lifecycle rules or run `attic` / `nix-cache-gc` periodically using `realpath`/last-accessed metadata. |
| **Runner stalls waiting for token refresh** | Static PAT registration tokens expire after 1 hour; if the service restarts later, registration fails. | Use a GitHub App installation token helper or a long-lived fine-grained runner registration token rotated via `sops-nix`. |
| **Canary passes health check, prod fails** | Health probe checks only HTTP 200 immediately after switch, missing delayed memory leaks or traffic-dependent errors. | Add a bake delay and query Prometheus error-rate / p99 latency SLOs before advancing to `deploy-production`. |
