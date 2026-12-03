---
title: Retrospective
---

# Retrospective

Completing a wipe-and-rebuild drill and verifying automated rollbacks marks the transition from building a NixOS system to operating one. A structured retrospective captures what actually failed under stress, formalizes deferred work without triggering an unnecessary rewrite, and establishes sustainable maintenance cadences.

## Auditing the build against reality

Compare the initial architecture plan (`docs/ARCHITECTURE.md`) against the artifacts and logs produced during [Disaster recovery](06-disaster-recovery.md) and [Rollback and tests](07-rollback-and-tests.md). Focus on measurable operational friction rather than aesthetic preferences:

| Audit area | Questions to answer from logs | Evidence source |
| :--- | :--- | :--- |
| **Rebuild time** | How long did cold-boot recovery take, and what percentage was evaluation vs binary downloads vs local compilation? | DR timing log (`docs/DR-PLAN.md`) |
| **Secret custody** | Did bootstrap require any undocumented manual file copies or plaintext environment variables? | `docs/SECRETS.md`, `sops`/`agenix` config |
| **Module coupling** | Could you disable or test a single service in `nixosTest` without pulling in unrelated host hardware or user config? | `flake.nix`, `nixosModules` |
| **Test fidelity** | Did CI catch broken units and proxy routes, or did faults only surface during live deployment? | `nix flake check` logs |
| **Runbook accuracy** | Could an operator unfamiliar with the repo execute every command in `docs/RUNBOOK.md` verbatim? | DR drill notes |

Record concrete findings in `docs/RETRO.md`. Avoid vague action items like "clean up modules"; write verifiable changes such as "extract `services.caddy` virtual host config from `hosts/edge-01.nix` into `modules/edge-proxy.nix` so `nixosTest` can import it standalone."

## Resisting the second-system rewrite

After shipping a first complete NixOS repository, the most common failure mode is immediately discarding the working layout to adopt a complex flake framework (`flake-parts`, `snowfall-lib`, `den`, or a custom `lib` abstraction) before any real scaling problem exists.

> [!WARNING]
> Rewriting a working single-host or small-fleet repository into a heavy meta-framework introduces evaluation indirection that obscures module options and slows down debugging during outages. Refactor only when a concrete pain point—such as duplicating the same 40-line module across four hosts—actually occurs.

Use a strict two-bucket triage in `docs/GAPS.md` and `docs/POST-FREEZE.md`:

- **Fix now (P0/P1):** Anything that broke during DR, left a secret unencrypted, caused a manual step during bootstrap, or allowed a broken service to pass `nix flake check`.
- **Defer with trigger (Post-freeze):** Multi-node mesh networking, custom remote builders, or flake-framework migrations. Attach an explicit promotion trigger to each deferred item (for example: "Add a dedicated binary cache when CI build time exceeds 10 minutes or when a second host is provisioned").

## The 2 AM cold-boot operability test

Documentation decays silently when the author relies on tribal knowledge. Validate `docs/RUNBOOK.md` and `docs/SECRETS.md` with a cold-boot review:

1. Check out the tagged release in a clean temporary directory with no shell history or cached environment variables.
2. Verify every path, flake output name, and hostname in `docs/RUNBOOK.md` matches `nix flake show --json` output:

```bash
# Verify documented flake outputs actually exist
nix flake show --json | jq '.nixosConfigurations | keys'
nix flake show --json | jq '.checks."x86_64-linux" | keys'
```

3. Verify offline recovery keys (age/SSH/GPG) are backed up in two independent locations and that their public keys match `.sops.yaml` or `secrets.nix`.
4. Confirm a second engineer—or yourself after a week away from the repo—can run a check, deploy a no-op change, and trigger a rollback using only the runbook.

## Steady-state maintenance cadence

A NixOS flake left untouched for six months accumulates a massive diff in `flake.lock`, making emergency security patches risky because updating `nixpkgs` for one CVE drags in dozens of unrelated service upgrades. Establish a predictable update loop:

### Weekly automated lock updates

Use a scheduled CI job or Renovate/GitHub Action to open a pull request updating `flake.lock` on a fixed cadence:

```bash
# Update all inputs and verify checks pass
nix flake update
nix flake check --print-build-logs
```

If `nix flake check` passes and `nvd diff` shows only expected patch bumps, merge. If a major service breaks, fix or pin the single offending input rather than stalling all updates.

### Inspecting closure diffs before deploying

Before pushing a `flake.lock` bump to production, build the new system derivation locally and inspect what actually changed:

```bash
# Build current and candidate closures
nix build .#nixosConfigurations.edge-01.config.system.build.toplevel -o result-new

# Compare package versions between running system and candidate
nvd diff /run/current-system ./result-new
```

`nvd diff` highlights kernel upgrades, systemd bumps, and database major version changes (for example, PostgreSQL `16 -> 17`) that require manual migration steps before activation.

### Nixpkgs release upgrades

Every six months, NixOS cuts a new stable release (for example, `nixos-25.11` to `nixos-26.05`). Follow a repeatable upgrade checklist:

1. Read the NixOS Release Notes for renamed/removed options and stateful service migrations.
2. Update the `nixpkgs` URL in `flake.nix` and run `nix flake update`.
3. Resolve deprecation warnings surfaced by `nixos-rebuild build` before deploying.
4. Keep `system.stateVersion` pinned to the original installation release unless you have explicitly migrated all stateful data directories (such as PostgreSQL clusters) to the new defaults.

> [!IMPORTANT]
> Never bump `system.stateVersion` as part of a routine `nixpkgs` upgrade. Changing `stateVersion` alters default data directory formats and database package versions, which can prevent existing services from starting.

## Common post-capstone failure modes

| Failure mode | Cause | Prevention |
| :--- | :--- | :--- |
| **Bitrot on `flake.lock`** | Skipping updates for months until a CVE forces an emergency jump | Automated weekly `nix flake update` PRs gated by `nix flake check` |
| **Silent cache misses** | `flake.lock` tracks `nixos-unstable` or uncached branches without CI warming | Pin to `nixos-XX.YY` and push CI outputs to a binary cache |
| **Untested manual hotfixes** | Editing `/etc` or running `nix profile install` on the live host | Keep `/etc` declarative; re-run `deploy-rs` or `nixos-rebuild` in CI |
| **Premature abstraction** | Rewriting working Nix files into custom DSLs mid-project | Enforce explicit triggers in `docs/POST-FREEZE.md` before refactoring |

To eliminate manual local builds and share verified artifacts across machines and contributors, move on to [Setting Up Binary Caches](../10-cicd/01-binary-caches.md).
