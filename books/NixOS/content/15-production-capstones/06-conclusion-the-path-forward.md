---
title: 'Conclusion: The Path Forward'
---

# Conclusion: The Path Forward

Operating NixOS reliably in production requires treating system configuration as a tested software artifact rather than a collection of ad-hoc server tweaks. Across the `desk` fleet, every layer—from Disko partitioning and `tmpfs` ephemeral roots to WireGuard meshes, `sops-nix` activation secrets, Colmena canary rollouts, and Restic disaster recovery—converges on one operational invariant: **the Git commit and `flake.lock` uniquely determine what runs on every machine**.

## Production Maturity Progression

Teams adopting NixOS in production succeed fastest when they sequence complexity instead of enabling every advanced pattern on day one:

| Stage | Scope | Core Primitives | Exit Criteria |
|---|---|---|---|
| 1. Developer Parity | Local tooling & CI | `flake.nix`, `devShells`, `direnv`, `nix flake check` | Zero "works on my machine" build drift across laptops and CI |
| 2. Single Immutable Host | Bastion or edge proxy | `nixosConfigurations`, `disko`, `sops-nix`, `systemd` hardening | Host rebuilds cleanly from scratch via `nixos-anywhere` |
| 3. Multi-Node Fleet | App, DB, and edge tiers | WireGuard mesh, `harmonia` cache, Colmena staged rollouts | Canary gate blocks bad `flake.lock` bumps before reaching `db-01` |
| 4. Attested & Air-Gapped | Regulated or DIL edge | TPM2/Secure Boot (`lanzaboote`), `systemd-bless-boot`, offline `nix copy` | Automated monthly DR restore drill passes RTO/RPO targets |

## Long-Term Fleet Maintenance

NixOS releases a new stable branch every six months (`25.11`, `26.05`, `26.11`), with roughly one month of security overlap after the successor ships. Sustaining a fleet across release boundaries depends on three disciplined habits.

### Weekly `flake.lock` Hygiene

Do not wait six months to update dependencies. Run an automated weekly CI job that updates `flake.lock`, builds every host closure, and executes `nixosTest` VM integration suites before opening a pull request:

```bash
# Weekly CI verification gate
nix flake update --commit-lock-file
nix flake check --print-build-logs
nix run nixpkgs#colmena -- build
```

When a `nixpkgs` bump breaks a module option or service behavior, isolating the regression to a one-week diff makes `git bisect` and `nix-diff` fast.

### `system.stateVersion` Discipline

Never bump `system.stateVersion` blindly when upgrading from `25.11` to `26.05`. `stateVersion` locks backward-incompatible on-disk data layouts (such as PostgreSQL `dataDir` versions or state directory paths). Keep `stateVersion` pinned to the NixOS release on which the host was originally formatted, and migrate stateful services explicitly when you intend to upgrade their data formats.

### Automated Pre-Merge Integration Gate

Use `checks.x86_64-linux` in `flake.nix` to boot real multi-VM topologies with `pkgs.testers.runNixOSTest` so regressions in `nftables`, `sops-nix`, or `caddy` are caught in CI before `colmena apply` ever touches production:

```nix
# flake.nix (integration test gate excerpt)
{
  checks.x86_64-linux.desk-smoke = pkgs.testers.runNixOSTest {
    name = "desk-fleet-smoke";
    nodes = {
      gw = { imports = [ ./hosts/gw-01.nix ]; };
      app = { imports = [ ./hosts/app-01.nix ]; };
    };
    testScript = ''
      start_all()
      app.wait_for_unit("desk-api.service")
      gw.wait_for_unit("caddy.service")
      gw.succeed("curl -fsS http://10.100.0.11:8080/healthz")
    '';
  };
}
```

## Ecosystem Trajectory in 2025–2026

Several shifts in the Nix ecosystem directly affect production architecture decisions going forward:

- **Evaluator & CLI diversity**: Alongside upstream CppNix (`2.24`–`2.36+` with lazy trees and parallel evaluation improvements), **Lix** provides a strict, community-maintained implementation focused on evaluator correctness, while **Determinate Nix** focuses on enterprise caching, FlakeHub integration, and parallel evaluation. Keep `flake.nix` compliant with standard flake schemas so fleets remain portable across implementations.
- **Image-based and appliance workflows**: Tools like `nixos-generators`, `disko-install`, and `systemd-sysupdate` increasingly complement traditional `nixos-rebuild switch` on immutable edge nodes, trading live-switching convenience for atomic A/B partition updates.
- **Declarative fleet frameworks**: Projects such as `clan-core` and `colmena` continue to standardize secret distribution, WireGuard mesh generation, and remote provisioning around pure flake outputs.

> [!TIP]
> Revisit [Production Architecture and Threat Model](01-enterprise-architecture-and-threat-model.md) whenever adding a new host role or external integration. Architecture drift starts the moment a port or secret is added to a Nix module without updating the threat model first.

## Failure-Mode Analysis for Ongoing Operations

| Operational Risk | Early Warning Signal | Corrective Action |
|---|---|---|
| Stale `flake.lock` security exposure | Host runs a `nixpkgs` commit older than 30 days | Automate weekly `nix flake update` PRs gated by `nix flake check` |
| Unnoticed deprecation breakage | `nixos-rebuild` emits evaluation warnings for renamed options | Treat evaluation warnings as CI failures in release-upgrade branches |
| Silent backup rot | `restic` timer succeeds, but database schema changed | Run automated monthly `restic restore` + `psql` verification in an isolated VM |
| Bus-factor concentration | Only one engineer holds the `ops_admin` SOPS/age key | Add at least two hardware-backed admin keys in `.sops.yaml` and run `sops updatekeys` |
