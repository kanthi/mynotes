---
title: Channel Promotion and CI Host Groups
---

# Channel Promotion and CI Host Groups

Running `nix flake update` directly against production hosts couples fleet stability to the instantaneous state of `nixpkgs-unstable`. A broken upstream package, a kernel regression, or a subtle systemd unit change reaches every server on the next deployment. Production NixOS fleets decouple upstream tracking from fleet rollout through **channel promotion**: an automated pipeline evaluates, builds, and tests a candidate `flake.lock` against staged host groups before any production machine sees the new closure.

## Channel Promotion Architecture

A promotion pipeline treats `flake.lock` as an immutable release artifact rather than a developer convenience. Instead of operators running `nix flake update` on laptops, a CI controller advances a candidate lockfile through discrete environments:

```text
nixpkgs-unstable ──▶ [Candidate Lock] ──▶ Eval & Build (nix-eval-jobs)
                                               │
                                               ▼
                                      VM Tests & Checks
                                               │
                                               ▼
                                      Canary Host Group ──▶ Bake Window (Metrics/SLO)
                                               │
                                               ▼
                                      Production Host Groups (Rolling Batches)
```

Each stage enforces a hard gate:

1. **Evaluation gate**: Every `nixosConfigurations.<host>` must evaluate without errors or Import From Derivation (IFD) stalls.
2. **Build and cache gate**: Every host's `config.system.build.toplevel` closure must build and upload to the shared binary cache before any host attempts activation.
3. **Integration gate**: Declarative NixOS VM tests (`checks.<system>.*`) validate critical services, firewall rules, and database migrations in isolated QEMU VMs.
4. **Canary gate**: A small subset of live hosts activates the new closure and holds it through a bake window while observability probes verify error rates and latency.
5. **Production rollout**: Remaining host groups pull pre-built closures from the binary cache and switch generations in controlled batches.

> [!IMPORTANT]
> Never let production hosts evaluate or build derivations locally during a rollout. Production deployments should only fetch signed store paths from the binary cache and run `switch-to-configuration`.

## Organizing CI Host Groups in a Flake

Grouping hosts by blast radius and statefulness lets CI target subsets of the fleet without hardcoding hostnames in workflow YAML. Refer to [Critical vs Non-Critical Hosts](03-critical-vs-noncritical.md) for the classification criteria; here we encode those groups directly in `flake.nix` so both `nix-eval-jobs` and deployment tools can query them.

```nix
# flake.nix (excerpt)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    nixpkgs-unstable.url = "github:NixOS/nixpkgs/nixos-unstable";
    deploy-rs.url = "github:serokell/deploy-rs";
  };

  outputs = { self, nixpkgs, deploy-rs, ... }@inputs:
    let
      lib = nixpkgs.lib;

      mkHost = { system ? "x86_64-linux", group, modules }:
        lib.nixosSystem {
          inherit system;
          specialArgs = { inherit inputs group; };
          modules = [ ./modules/common.nix ] ++ modules;
        };

      hosts = {
        edge-canary-01 = mkHost {
          group = "canary";
          modules = [ ./hosts/edge-canary-01 ];
        };
        ci-runner-01 = mkHost {
          group = "ci";
          modules = [ ./hosts/ci-runner-01 ];
        };
        web-prod-01 = mkHost {
          group = "prod-stateless";
          modules = [ ./hosts/web-prod-01 ];
        };
        pg-prod-01 = mkHost {
          group = "prod-stateful";
          modules = [ ./hosts/pg-prod-01 ];
        };
      };

      hostsInGroup = targetGroup:
        lib.filterAttrs (_: cfg: cfg.config._module.specialArgs.group == targetGroup) hosts;
    in
    {
      nixosConfigurations = hosts;

      # Expose group manifests as JSON-serializable flake outputs for CI
      ciHostGroups = {
        canary = builtins.attrNames (hostsInGroup "canary");
        ci = builtins.attrNames (hostsInGroup "ci");
        prod-stateless = builtins.attrNames (hostsInGroup "prod-stateless");
        prod-stateful = builtins.attrNames (hostsInGroup "prod-stateful");
      };

      # Aggregate toplevel derivations per group for single-command CI builds
      packages.x86_64-linux =
        let
          mkGroupDrv = name: groupHosts:
            nixpkgs.legacyPackages.x86_64-linux.linkFarm "group-${name}" (
              lib.mapAttrsToList (hostName: cfg: {
                name = hostName;
                path = cfg.config.system.build.toplevel;
              }) groupHosts
            );
        in
        {
          group-canary = mkGroupDrv "canary" (hostsInGroup "canary");
          group-ci = mkGroupDrv "ci" (hostsInGroup "ci");
          group-prod-stateless = mkGroupDrv "prod-stateless" (hostsInGroup "prod-stateless");
          group-prod-stateful = mkGroupDrv "prod-stateful" (hostsInGroup "prod-stateful");
        };
    };
}
```

Separating `ciHostGroups` and `linkFarm` group derivations achieves two operational goals:

- **Single-command group builds**: `nix build .#group-canary` builds every canary system closure in one invocation and produces a unified GC root.
- **Dynamic CI matrices**: A CI script reads `nix eval --json .#ciHostGroups.prod-stateless` instead of maintaining duplicate host lists in GitHub Actions or Forgejo workflows.

## Parallel Evaluation with `nix-eval-jobs`

Standard `nix flake check` evaluates every output sequentially in a single `nix` process. On a fleet of 30+ NixOS hosts across `x86_64-linux` and `aarch64-linux`, single-threaded evaluation routinely hits 8–16 GB of RSS and stalls CI for tens of minutes.

`nix-eval-jobs` spawns isolated worker processes with bounded memory per worker, emitting one JSON line per derivation (`drvPath`, `outputs`, `attr`, `error`):

```bash
# Evaluate all NixOS system toplevels in parallel with bounded worker memory
nix eval --json .#nixosConfigurations --apply 'builtins.attrNames' | jq -r '.[]'

nix-eval-jobs \
  --flake .#packages.x86_64-linux \
  --workers 4 \
  --max-memory-size 2048 \
  --gc-roots-dir /var/cache/nix-eval-gc \
  --check-cache-status \
  > eval-jobs.jsonl
```

Key flags for production CI:

- `--workers 4` and `--max-memory-size 2048`: Caps each evaluator at 2 GiB; when a worker exceeds the limit, it exits cleanly and a fresh worker takes the next attribute.
- `--gc-roots-dir`: Pins evaluated `.drv` files so background `nix-collect-garbage` does not delete derivations between evaluation and build.
- `--check-cache-status`: Queries configured `substituters` and marks `isCached: true` for derivations already present in the binary cache, letting CI skip redundant build scheduling.

To feed uncached derivations directly into `nix build` and push them to the binary cache:

```bash
# Build only uncached group derivations and print store paths
jq -r 'select(.error == null and .isCached == false) | .drvPath + "^*"' eval-jobs.jsonl \
  | xargs -r nix build --no-link --print-out-paths
```

> [!WARNING]
> If any module uses Import From Derivation (IFD)—such as `builtins.readFile (pkgs.runCommand ...)`—`nix-eval-jobs` must stop and realize that derivation synchronously during evaluation unless `--force-recurse` and appropriate build permissions are available. Eliminate IFD from NixOS host configurations to keep evaluation fast and pure.

## Automated Promotion Workflow

A two-branch or PR-based promotion model gives operators an auditable trail of every `flake.lock` transition. In this pattern:

- `main` holds the production-promoted `flake.lock` and host definitions.
- A scheduled CI job updates `flake.lock` on a `chore/flake-update` branch, builds all `group-*` targets, runs `nix flake check`, and opens a pull request.
- Merging the PR triggers canary deployment, followed by manual or metric-gated production deployment.

```yaml
# .github/workflows/channel-promote.yml
name: Channel Promotion
on:
  schedule:
    - cron: "0 4 * * 1,4" # Monday and Thursday at 04:00 UTC
  workflow_dispatch:

permissions:
  contents: write
  pull-requests: write

jobs:
  update-and-verify:
    runs-on: [self-hosted, nixos]
    steps:
      - uses: actions/checkout@v4

      - name: Update flake inputs
        run: |
          nix flake update --commit-lock-file

      - name: Parallel evaluate and build all host groups
        run: |
          nix-eval-jobs --flake .#packages.x86_64-linux \
            --workers 4 --max-memory-size 2048 > eval.jsonl
          if jq -e 'select(.error != null)' eval.jsonl; then
            echo "Evaluation failure detected"
            jq 'select(.error != null)' eval.jsonl
            exit 1
          fi
          nix build --no-link \
            .#group-canary \
            .#group-ci \
            .#group-prod-stateless \
            .#group-prod-stateful

      - name: Run NixOS integration checks
        run: nix flake check --no-build && nix build --no-link .#checks.x86_64-linux.smoke

      - name: Push closures to binary cache
        run: |
          nix copy --to "s3://nix-cache-prod?region=us-east-1" \
            .#group-canary .#group-ci .#group-prod-stateless .#group-prod-stateful

      - name: Open promotion pull request
        uses: peter-evans/create-pull-request@v7
        with:
          branch: chore/promote-flake-lock
          title: "chore(flake): promote tested nixpkgs lockfile"
          body: |
            Automated channel promotion run.
            - Evaluated all CI host groups via `nix-eval-jobs`
            - Built all closures and pushed to binary cache
            - Passed `checks.x86_64-linux.smoke`
```

## CI Host Group Isolation

Dedicated CI hosts (`group-ci`) deserve separate lifecycle rules from stateless web nodes or stateful databases:

- **Pin CI runners behind `canary`**: Build runners execute untrusted or semi-trusted PR code and perform heavy `/nix/store` writes. If a `nixpkgs` update breaks `nix-daemon`, `systemd-oomd`, or container networking on `ci-runner-01`, your entire promotion pipeline loses its ability to build rollbacks.
- **Dual-track updates**: Apply security-critical host updates to `ci` hosts immediately via a targeted `nix flake update` of `nixpkgs` only after verifying `nix build .#group-ci` on a fallback builder, or maintain at least two runners in staggered promotion waves (`ci-wave-a` and `ci-wave-b`).

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Evaluator OOM** | Single-process `nix flake check` evaluates 20+ full `nixosSystem` closures in one heap. | Replace with `nix-eval-jobs --workers N --max-memory-size 2048`. |
| **Partial Cache Population** | CI builds `group-canary`, pushes it, then times out before building `group-prod-stateful`; merging the PR leaves prod without cached paths. | Require all `group-*` builds and `nix copy` steps to succeed in the same CI job before opening or merging the promotion PR. |
| **Version Skew Across Groups** | Operators run `nix flake update` for one host (`nix flake lock --update-input`) without rebuilding other groups. | Maintain a single `flake.lock` per fleet repository and promote it atomically across groups. |
| **Silent Runtime Regression** | Package compiles and systemd unit starts, but runtime behavior degrades (e.g., TLS handshake or memory leak). | Enforce a timed canary bake window with automated Prometheus/SLO checks before triggering `prod-stateless` and `prod-stateful`. |
| **Broken Rollback Path** | `nix-collect-garbage -d` deletes the previous generation on a host right before a bad promotion. | Retain at least the last 5–10 generations (`--delete-older-than 14d`) and keep `system.autoUpgrade.enable = false` when using CI-driven push deployments. |
