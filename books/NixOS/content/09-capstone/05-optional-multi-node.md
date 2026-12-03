---
title: 'Capstone: optional multi-node bar'
---

# Capstone: optional multi-node bar

Before wiping a disk in a disaster recovery drill, the repository needs an immutable, tagged baseline. Feature freeze discipline stops scope creep, locks `flake.lock` inputs, and records any known waivers in `docs/GAPS.md`. If hardware headroom allows, this stage is also the controlled gate for adding a second target node (`nix-target-02`) without destabilizing the primary host.

## Feature freeze and baseline tagging

A disaster recovery drill tests whether a **known** commit rebuilds a host from bare disk. Running a wipe against a moving `capstone-a` branch invalidates timing measurements and makes post-mortem debugging impossible when a build fails mid-recovery.

Execute the freeze checklist in sequence:

1. **Verify clean working tree**: Confirm `git status` is clean and no untracked secrets or temporary overrides remain.
2. **Audit `flake.lock` freshness**: Run `nix flake metadata` to record exact `nixpkgs`, `disko`, and `sops-nix` revisions. Do not run `nix flake update` after this point until DR completes.
3. **Run full verification**: Execute `nix flake check --print-build-logs` and confirm all evaluation and `nixosTest` checks pass.
4. **Record waivers**: Move any deferred ideas (HA PostgreSQL, BGP routing, secondary regions) into `docs/POST-FREEZE.md` and verify `docs/GAPS.md` lists only accepted waivers.
5. **Create an annotated git tag**:

```bash
git tag -a capstone-a-v1.0 -m "Capstone A feature freeze: green flake checks, secrets, deploy-rs, runbook"
git push origin capstone-a-v1.0
```

Save the tag metadata and closure hash to `~/lab/nixos/capstone/freeze/`:

```bash
git show capstone-a-v1.0 --stat > ~/lab/nixos/capstone/freeze/tag-summary.txt
nix flake metadata --json > ~/lab/nixos/capstone/freeze/flake-metadata.json
```

> [!CAUTION]
> Never perform a destructive wipe-and-rebuild drill without a pushed annotated freeze tag and an offline backup of your `age` operator key and host SSH keys. If the local disk is wiped before keys are exported, encrypted secrets in git become permanently unrecoverable.

## Deciding on a second node

Adding a second node (`nix-target-02`, `10.77.0.21`) validates that shared modules under `modules/nixos/` truly abstract host identity rather than relying on implicit assumptions about `nix-target-01`. However, on a 16 GB RAM lab host (such as the HP EliteBook 2570p profile), running `nix-dev` plus two target VMs simultaneously can exhaust memory and trigger OOM kills during parallel builds.

| Condition | Action |
| :--- | :--- |
| Primary host `nix-target-01` has any open P0 gap or failing `nixosTest` | Skip multi-node; fix Capstone A first |
| Lab hypervisor has < 24 GB RAM or < 20 GB free disk | Skip multi-node or test `nix-target-02` only as a `nixosTest` VM |
| Capstone A is green and hypervisor has sufficient RAM/disk | Add `nix-target-02` as a lightweight secondary node sharing `modules/nixos/` |

## Adding nix-target-02 cleanly

If you proceed with the optional second node, share role modules (`base.nix`, `users.nix`, `ssh-hardening.nix`) and isolate per-host values in `hosts/nix-target-02/default.nix`. Each host must have its own `age` recipient in `.sops.yaml` so compromising `nix-target-02` does not expose secrets belonging to `nix-target-01`.

```nix
# flake.nix (multi-node excerpt)
nixosConfigurations = {
  nix-target-01 = nixpkgs.lib.nixosSystem {
    inherit system;
    modules = [
      disko.nixosModules.disko
      sops-nix.nixosModules.sops
      ./hosts/nix-target-01/default.nix
      ./modules/nixos/base.nix
      ./modules/nixos/users.nix
      ./modules/nixos/capstone-app.nix
      ./modules/nixos/front-door.nix
    ];
  };

  nix-target-02 = nixpkgs.lib.nixosSystem {
    inherit system;
    modules = [
      disko.nixosModules.disko
      sops-nix.nixosModules.sops
      ./hosts/nix-target-02/default.nix
      ./modules/nixos/base.nix
      ./modules/nixos/users.nix
    ];
  };
};
```

Extend `deploy.nodes` in `flake.nix` to include `nix-target-02` and deploy both nodes sequentially or via `colmena` (see [Colmena](../07-ops-and-fleet/04-colmena.md)):

```bash
nix run nixpkgs#deploy-rs -- .#nix-target-02
```

### Validating cross-node separation

Confirm that `nix-target-02` receives base hardening and user accounts without pulling in `capstone-app` secrets:

```bash
ssh ops@10.77.0.21 "systemctl is-active sshd && test ! -e /run/secrets/app_api_token && echo PASS"
```

## Freeze and multi-node failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `nix flake check` fails after adding `nix-target-02` | Shared module hardcodes `nix-target-01` hostname or IP | Parameterize via `lib.mkOption` and set per-host values in `hosts/<name>/` |
| `nix-target-02` cannot decrypt its own `sops` file | `.sops.yaml` creation rule regex only matches `nix-target-01.yaml` | Add a host-specific `path_regex` rule and scan `nix-target-02` SSH host key |
| Hypervisor OOM-kills QEMU guest during dual-node deploy | Insufficient RAM for simultaneous evaluation and two running VMs | Set `nix.settings.max-jobs = 2;` or evaluate on `nix-dev` before activating |
| Scope creep delays DR drill indefinitely | Unplanned features added directly to `capstone-a` | Move new features to `docs/POST-FREEZE.md` and tag `capstone-a-v1.0` |

With the freeze tag pushed and any optional second node validated, proceed to [Disaster recovery notes](06-disaster-recovery.md) to execute a timed wipe-and-rebuild drill.
