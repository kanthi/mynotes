---
title: Colmena
---

# Colmena

**Goal:** Express a production-shaped hive with **Colmena** (`colmenaHive`), deploy tagged subsets in parallel, deliver out-of-store secrets with `deployment.keys`, run fleet-wide commands with `colmena exec`, and know exactly when Colmena wins over `deploy-rs`—and how to compensate for Colmena's lack of `magicRollback`. Hosts pin **NixOS 26.05**.

> [!NOTE]
> [`deploy-rs`](03b-deploy-rs-2026-and-app-profiles.md) is built around per-profile activation and automatic network rollback (`autoRollback` + `magicRollback`). **Colmena** ([official manual](https://colmena.cli.rs/), [GitHub](https://github.com/nix-community/colmena)) is a stateless Rust deployment tool built around **hives**: many NixOS hosts, shared defaults, tag algebra (`@web`, `@db`, `@canary`), parallel builds and SSH pushes, out-of-store key uploads, and `colmena exec`.

---

## Why it matters

One remote deploy proves the pipe. Real fleets need **host selection**, **shared baselines**, **parallel throughput**, and **blast-radius control**. Colmena's hive model maps directly onto role-based infrastructure and wraps `nix-instantiate` and `nix-copy-closure` with a clean Rust CLI and progress display—with no state database to drift or corrupt.

![Colmena Hive Architecture and Parallel Fleet Push](../../images/diagram-nix-colmena-hive.svg)

---

## Theory 1 — Hive mental model

A Colmena **hive** is a single Nix attribute set describing every host in your fleet alongside shared evaluation metadata and default modules:

| Attribute | Role |
|-----------|------|
| `meta.nixpkgs` | Default `nixpkgs` package set used to evaluate nodes |
| `meta.nodeNixpkgs.<name>` | Per-node `nixpkgs` override (e.g. `aarch64-linux` hosts or a pinned release) |
| `meta.specialArgs` / `meta.nodeSpecialArgs` | Inject flake `inputs` or helper libraries into all or specific nodes |
| `defaults` | NixOS module(s) automatically imported by every node in the hive |
| `<nodeName>` | Per-host NixOS configuration plus Colmena's `deployment.*` options |
| `deployment.tags` | Labels (`[ "web" "canary" ]`) used to slice the fleet at deploy time |
| `deployment.keys` | Out-of-store secrets uploaded to `/run/keys` (tmpfs) on target hosts |

Because every node is evaluated inside the same hive, any host can even inspect `nodes.<otherHost>.config` (for example, to gather WireGuard public keys or Prometheus scrape targets across the fleet) without maintaining a separate inventory file.

---

## Theory 2 — Modern flake output (`colmenaHive`)

Modern Colmena supports a typed flake output (`outputs.colmenaHive`) built with `colmena.lib.makeHive`, which exposes the hive in a schema-friendly format while keeping `outputs.colmena` readable.

```nix
{
  description = "Production-style Colmena hive on NixOS 26.05";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    colmena.url = "github:zhaofengli/colmena";
    colmena.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { self, nixpkgs, colmena, ... }@inputs:
    let
      # Shared host module imports keep nixosConfigurations and Colmena in sync
      commonModules = [ ./modules/profiles/baseline.nix ];
    in
    {
      colmenaHive = colmena.lib.makeHive self.outputs.colmena;

      colmena = {
        meta = {
          nixpkgs = import nixpkgs { system = "x86_64-linux"; };
          # Override nixpkgs for ARM64 nodes without duplicating the hive
          nodeNixpkgs = {
            edge-arm-01 = import nixpkgs { system = "aarch64-linux"; };
          };
          specialArgs = { inherit inputs; };
        };

        defaults = { pkgs, ... }: {
          imports = commonModules;
          system.stateVersion = "26.05";
          deployment = {
            targetUser = "deploy";
            buildOnTarget = false; # build locally or on builders, push closures
            tags = [ "all" ];
          };
        };

        canary-01 = { ... }: {
          deployment = {
            targetHost = "192.0.2.10";
            tags = [ "web" "canary" ];
          };
          imports = [ ./hosts/canary-01/configuration.nix ];
        };

        web-01 = { ... }: {
          deployment = {
            targetHost = "192.0.2.11";
            tags = [ "web" ];
          };
          imports = [ ./hosts/web-01/configuration.nix ];
        };

        db-01 = { ... }: {
          deployment = {
            targetHost = "192.0.2.20";
            tags = [ "db" ];
            # Build directly on a beefy remote host if desired
            buildOnTarget = true;
          };
          imports = [ ./hosts/db-01/configuration.nix ];
        };
      };
    };
}
```

### Installing or running Colmena

Colmena is packaged in `nixpkgs` and also publishes a binary cache at `https://colmena.cachix.org`:

```bash
# Run directly from nixpkgs without installing globally
nix shell nixpkgs#colmena -c colmena --version

# Or expose it in your repo's devShell alongside sops / age / nixos-anywhere
nix develop -c colmena --help
```

---

## Theory 3 — Tag algebra, canaries, and parallelism

Colmena's `--on` selector supports hostnames, `@tag` groups, glob patterns, and comma-separated combinations. Combined with `--parallel` (`-p`), this is your primary blast-radius control.

| Selector | Matches | Typical use |
|----------|---------|-------------|
| `--on @canary` | Only nodes tagged `canary` | First wave of any rollout |
| `--on @web` | All nodes tagged `web` | Full web tier |
| `--on 'web-*'` | Nodes matching glob `web-*` | Numbered worker pools |
| `--on canary-01,web-01` | Explicit node list | Targeted hotfix |
| `--on @all` (or omitted) | Entire hive | Avoid for risky changes |

### Recommended two-phase canary workflow

```bash
# 1. Evaluate and build closures locally without touching any host
colmena build --on @web

# 2. Deploy to the canary first (serial, 1 host at a time)
colmena apply --on @canary -p 1

# 3. Verify service health on the canary before touching the rest
colmena exec --on @canary -- systemctl is-active nginx

# 4. Roll out to the remaining web hosts in controlled batches
colmena apply --on 'web-*' -p 3
```

### Controlling concurrency (`--parallel` / `-p`)

By default, Colmena deploys multiple hosts concurrently. High parallelism is fast for routine package updates, but dangerous for correlated changes (firewall rules, SSH config, kernel upgrades, database restarts):

- Use `-p 1` (serial) for firewall, SSH, bootloader, or stateful database changes.
- Use `-p 3` or `-p 5` for stateless web/worker tiers after `@canary` passes.
- Pass `--eval-node-limit` if evaluating a very large hive causes memory pressure on your workstation or CI runner.

---

## Theory 4 — Subcommands: build, apply, apply-local, eval, exec

Colmena separates evaluation, building, key upload, activation, and ad-hoc command execution into explicit subcommands:

| Command | What it does | Risk level |
|---------|--------------|------------|
| `colmena eval -E '...'` | Evaluate an arbitrary Nix expression against the hive (great for CI/inventory queries) | None (read-only) |
| `colmena build --on @web` | Evaluate and build system closures locally without copying or activating | Low |
| `colmena apply dry-activate --on @web` | Copy closures and show what `switch-to-configuration` would restart, without switching | Low |
| `colmena apply test --on @canary` | Activate immediately, **do not** add to bootloader (reboot reverts to previous generation) | Medium |
| `colmena apply boot --on @db` | Install new bootloader entry, activate only on next scheduled reboot | Medium |
| `colmena apply switch --on @web` | Copy, update bootloader, and activate immediately (default for `colmena apply`) | High |
| `colmena upload-keys --on @web` | Upload `deployment.keys` without running a full system switch | Medium |
| `colmena apply-local --sudo` | Apply the configuration for the current local machine (see [local deployment docs](https://colmena.cli.rs/unstable/features/apply-local.html)) | Medium |
| `colmena exec --on @web -- <cmd>` | Run a command in parallel across selected hosts over SSH | Depends on `<cmd>` |

### Fleet inspection with `colmena exec`

`colmena exec` turns your hive tags into a lightweight parallel SSH runner—no separate Ansible inventory required:

```bash
# Check kernel versions and NixOS generations across all web nodes
colmena exec --on @web -- uname -r

# Verify disk usage on /nix/store across the entire fleet
colmena exec -- df -h /nix/store

# Inspect a failing systemd unit across database nodes
colmena exec --on @db -- systemctl status postgresql --no-pager
```

### Local deployment (`colmena apply-local`)

To manage your workstation or a jumpbox from the same hive, enable `deployment.allowLocalDeployment = true` and set `deployment.targetHost = null` so accidental fleet-wide `colmena apply` runs skip it:

```nix
workstation = { ... }: {
  deployment = {
    allowLocalDeployment = true;
    targetHost = null;
    tags = [ "local" ];
  };
  imports = [ ./hosts/workstation/configuration.nix ];
};
```

Then on that machine:

```bash
colmena apply-local --sudo
```

---

## Theory 5 — Out-of-store secrets with `deployment.keys`

Unlike `sops-nix` or `agenix` (which decrypt encrypted files on the target host using the host's key), Colmena has a built-in **push-based secret mechanism** called `deployment.keys`. Secrets are read on the deploying workstation (from a local file or by running a local command like `sops -d` or `pass`) and streamed over SSH directly into `/run/keys` (a `tmpfs` mount) on the target—never touching `/nix/store`.

```nix
web-01 = { ... }: {
  deployment = {
    targetHost = "192.0.2.11";
    tags = [ "web" ];

    keys."api.env" = {
      # Run locally on the deployer; stdout is streamed to /run/keys/api.env
      keyCommand = [ "sops" "-d" "./secrets/web-01-api.env" ];
      destDir = "/run/keys";
      user = "myapi";
      group = "myapi";
      permissions = "0400";
      # "pre-activation" ensures the key exists before systemd starts the unit
      uploadAt = "pre-activation";
    };
  };

  systemd.services.myapi = {
    after = [ "api.env-key.service" ];
    wants = [ "api.env-key.service" ];
    serviceConfig.EnvironmentFile = "/run/keys/api.env";
  };
};
```

### `deployment.keys` vs `sops-nix` / `agenix`

| Dimension | Colmena `deployment.keys` | `sops-nix` / `agenix` |
|-----------|---------------------------|------------------------|
| Where decryption happens | Deployer workstation / CI | Target host at boot & activation |
| Survives host reboot without re-deploy? | **No** (stored in `/run/keys` tmpfs; must run `colmena upload-keys` or use `destDir` on persistent disk) | **Yes** (decrypted automatically on every boot from encrypted files in the closure) |
| Key rotation speed | Instant (`colmena upload-keys --on @web`) | Requires re-encrypting & deploying |
| Best fit | Ephemeral tokens, CI-injected credentials, fast rotation | Long-lived host secrets that must survive unattended reboots |

> [!WARNING]
> Because `/run/keys` lives in `tmpfs`, a host that reboots unexpectedly will lose keys placed there until `colmena upload-keys` runs again (unless you set `destDir` to a persistent path). For services that must come up unattended after a power cycle, prefer [`sops-nix`](../05-services-and-security/02-sops-nix.md) or [`agenix`](../05-services-and-security/03-agenix.md), and use `deployment.keys` for secrets you explicitly want to remain memory-only.

---

## Theory 6 — Rollback & safety trade-offs (Colmena vs `deploy-rs`)

The single biggest architectural difference between **Colmena** and **`deploy-rs`** is **automatic rollback**:

- **`deploy-rs`** provides `autoRollback` (reverts if activation exits non-zero) and `magicRollback` (reverts automatically via a target-side canary timer if SSH connectivity is lost after switching—e.g. from a bad firewall or `sshd` rule), plus multi-profile non-system deployments. See [deploy-rs 1.0 & 4-layer rollback](03b-deploy-rs-2026-and-app-profiles.md).
- **Colmena** is intentionally stateless and delegates activation directly to `switch-to-configuration`. It has **no built-in `magicRollback`**. If you push a broken nftables rule to `@all` in parallel, you can lock yourself out of the entire fleet at once.

### How production teams make Colmena safe

1. **Test firewall and SSH changes with `colmena apply test --on @canary`:** Because `test` does not write a bootloader entry, a hard power cycle via IPMI/cloud console immediately boots back into the last known-good generation.
2. **Enforce canary-first, serial-for-risky rollouts:** Always push `@canary` first (`-p 1`), verify with `colmena exec`, and only then roll out to `@web`.
3. **Keep an out-of-band lifeline:** Pair Colmena with IPMI/serial console access or the [deployment lifeline pattern](15b-deployment-lifeline-tmux-et-btop.md) for sensitive network edits.
4. **Use `colmena build` in CI:** Catch every evaluation and build failure in pull requests before anyone runs `colmena apply`.
5. **Know when to pick `deploy-rs` instead:** If you manage 1–10 remote VPSes without reliable out-of-band console access, or you need independent non-system application profiles, `deploy-rs` is the safer default.

---

## Theory 7 — Sharing `nixosConfigurations` without drift

Never maintain two separate configuration trees for `nixosConfigurations` (used by `nixos-rebuild`, `nixos-anywhere`, and `nixosTest`) and `colmena`. Export the same host modules from both, or derive `nixosConfigurations` directly from `colmenaHive.nodes`:

```nix
# Inside flake outputs:
colmenaHive = colmena.lib.makeHive self.outputs.colmena;

# Reuse the exact evaluated NixOS configurations from the hive
nixosConfigurations = self.outputs.colmenaHive.nodes;
```

That way, `nixos-rebuild build --flake .#web-01`, `nixos-anywhere --flake .#web-01`, and `colmena apply --on web-01` all build the exact same system derivation.

---

## Worked example — three-node hive with canary, keys, and local node

```nix
{
  description = "Three-node Colmena hive (local + canary + web)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    colmena.url = "github:zhaofengli/colmena";
    colmena.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { self, nixpkgs, colmena, ... }: {
    colmenaHive = colmena.lib.makeHive self.outputs.colmena;
    nixosConfigurations = self.outputs.colmenaHive.nodes;

    colmena = {
      meta.nixpkgs = import nixpkgs { system = "x86_64-linux"; };

      defaults = {
        deployment.tags = [ "all" ];
        services.openssh.enable = true;
        system.stateVersion = "26.05";
      };

      workstation = {
        deployment = {
          allowLocalDeployment = true;
          targetHost = null;
          tags = [ "local" ];
        };
        environment.etc."hive-proof".text = "workstation\n";
      };

      canary-01 = {
        deployment = {
          targetHost = "192.0.2.50";
          targetUser = "root";
          tags = [ "vm" "web" "canary" ];
        };
        environment.etc."hive-proof".text = "canary-01\n";
        imports = [ ./hosts/canary-01.nix ];
      };

      web-01 = {
        deployment = {
          targetHost = "192.0.2.51";
          targetUser = "root";
          tags = [ "vm" "web" ];
        };
        environment.etc."hive-proof".text = "web-01\n";
        imports = [ ./hosts/web-01.nix ];
      };
    };
  };
}
```

Rollout commands:

```bash
# 1. Build all VM nodes locally
colmena build --on @vm

# 2. Test on canary first (does not touch bootloader)
colmena apply test --on @canary -p 1

# 3. Verify proof file via colmena exec
colmena exec --on @canary -- cat /etc/hive-proof

# 4. Promote canary + web-01 to switch
colmena apply switch --on @web -p 2
```

---

## Lab — multi-step

Suggested notes: `~/lab/nixos/ops/colmena`

### Step 1 — Verify Colmena in a shell

```bash
nix shell nixpkgs#colmena -c colmena --version
```

### Step 2 — Define a `colmenaHive` with `defaults`

Expose `colmenaHive = colmena.lib.makeHive self.outputs.colmena;` and `nixosConfigurations = self.outputs.colmenaHive.nodes;` with baseline SSH and `system.stateVersion = "26.05"`.

### Step 3 — Add at least two nodes

Configure one local node (`allowLocalDeployment = true; targetHost = null;`) and one or two disposable VMs with distinct `hive-proof` files and `@canary` / `@web` tags.

### Step 4 — Build and eval before touching hosts

```bash
colmena build --on @vm
colmena eval -E '{ nodes, ... }: builtins.attrNames nodes'
```

### Step 5 — Canary test, then switch

```bash
colmena apply test --on @canary -p 1
colmena exec --on @canary -- cat /etc/hive-proof
colmena apply switch --on @vm -p 2
```

### Step 6 — Test `deployment.keys`

Add a non-sensitive test secret via `keyCommand = [ "echo" "demo-token" ];`, run `colmena upload-keys --on @canary`, and verify permissions on `/run/keys/<name>` with `colmena exec`.

### Step 7 — Write your blast-radius & tool decision card

Document your rollout order (`@canary` -> `@web` -> `@db`), concurrency limits (`-p 1` for firewall/SSH), and whether your fleet belongs on Colmena, [`deploy-rs`](03b-deploy-rs-2026-and-app-profiles.md), or a pull-based tool like [`comin`](04b-nixos-anywhere-comin-and-deploy-landscape.md).

---

## Exercises

1. Design a tag scheme for `web`, `db`, `observability`, `canary`, and `eu-central` regions, and write the exact `colmena apply` commands for a phased rollout.
2. Write a CI check using `colmena eval` and `colmena build` that validates every node in the hive without requiring SSH keys.
3. Explain what happens to a service using `/run/keys/api.env` after an unexpected host reboot, and compare two fixes (persistent `destDir` vs migrating that secret to `sops-nix`).
4. Convert a 3-node `deploy-rs` configuration into a `colmenaHive` while keeping `nixosConfigurations` shared.
5. Design a safe procedure for rotating `services.openssh.settings` across 20 Colmena nodes without risking fleet-wide lockout.

---

## Common gotchas

| Symptom / mistake | What to do |
|-------------------|------------|
| Applied `@all` by accident | Always pass `--on @canary` or `--on @<role>`; consider a wrapper script that refuses empty `--on` |
| Firewall change locked out SSH | Colmena has no `magicRollback`—use `colmena apply test --on @canary -p 1` and verify console access first |
| Service fails after reboot because `/run/keys` is empty | `/run/keys` is `tmpfs`; move boot-critical secrets to `sops-nix`/`agenix` or set a persistent `destDir` |
| Hive evaluation is slow or OOMs | Trim `specialArgs`, modularize heavy imports, or pass `--eval-node-limit` |
| Drift between `nixosConfigurations` and `colmena` | Derive `nixosConfigurations = self.outputs.colmenaHive.nodes;` |
| Mixed `x86_64-linux` and `aarch64-linux` nodes fail to eval | Set `meta.nodeNixpkgs.<armNode> = import nixpkgs { system = "aarch64-linux"; };` |
| Local machine deployed during remote push | Set `deployment.targetHost = null;` alongside `allowLocalDeployment = true;` |

---

## Checkpoint

- [ ] `colmenaHive` evaluates cleanly and shares definitions with `nixosConfigurations`
- [ ] `colmena build` and `colmena eval` succeed before any SSH push
- [ ] Canary-first rollout (`--on @canary` then `--on @web`) verified with `colmena exec`
- [ ] `deployment.keys` reboot trade-off understood vs `sops-nix`/`agenix`
- [ ] Rollback mitigation documented (since Colmena lacks `magicRollback`)

### References

- [Colmena Manual](https://colmena.cli.rs/) — official documentation for hive schema, tags, `deployment.keys`, and CLI flags
- [nix-community/colmena](https://github.com/nix-community/colmena) — source repository, issue tracker, and Cachix cache details
- [Colmena Local Deployment](https://colmena.cli.rs/unstable/features/apply-local.html) — `allowLocalDeployment` and `colmena apply-local`
- Next chapter: [`nixos-anywhere`, `comin`, and the NixOS Deployment Landscape](04b-nixos-anywhere-comin-and-deploy-landscape.md)
