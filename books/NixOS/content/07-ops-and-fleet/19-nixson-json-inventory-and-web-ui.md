---
title: "Nixson: Ansible-Style JSON Inventory and Web UI for NixOS Fleets"
---

# Nixson: Ansible-Style JSON Inventory and Web UI for NixOS Fleets

Most NixOS fleet tools expect every operator to edit Nix expressions directly in Git and trigger deployments from a CLI (`deploy-rs`, `colmena`, or `clan`). **[Nixson](https://github.com/trexpert/nixson)** (also mirrored on [Codeberg](https://codeberg.org/trexpert/nixson)) takes a different approach: it models a fleet as an **Ansible-style JSON inventory** backed by Git, paired with a self-hosted **web UI** for editing templates, overriding per-host settings, provisioning new nodes with [nixos-anywhere](04b-nixos-anywhere-comin-and-deploy-landscape.md), and running SSH rebuilds individually or in batches.

> [!NOTE]
> Nixson (MIT-licensed, first published in December 2026 at `v0.15.x`) is experimental and under active development. GitHub is the primary repository for issues, pull requests, and private security reports, while Codeberg serves as a read-only mirror. Evaluate it against a disposable test inventory and target VM before pointing it at production hosts.

## How JSON Becomes NixOS Configuration

Nixson does not replace the NixOS module system with a separate templating engine. Instead, a small NixOS module—`modules/inventory.nix`—bridges the JSON inventory into normal flake evaluation:

1. In your root `flake.nix`, each host's `nixpkgs.lib.nixosSystem` imports `./modules/inventory.nix` and passes its inventory basename via `specialArgs.machineName` (for example, `specialArgs.machineName = "demo";`).
2. During Nix evaluation, `inventory.nix` reads `inventory/machines/<machineName>.json`, loads the base template named by that machine from `inventory/templates/<template>.json`, and overlays the machine's overrides on top.
3. The module concatenates the template and host module lists, resolves top-level package names against the flake's `nixpkgs`, maps user SSH key names from `inventory/pubkeys.json`, and merges the resulting options into the NixOS configuration.

Because the translation happens at standard Nix evaluation time, you are never locked into the web console—you can edit the JSON files by hand in Git and run normal `nixos-rebuild` or CI checks against the exact same flake.

### Managed Repository Layout

A NixOS configuration repository managed by Nixson follows a predictable directory layout:

```text
flake.nix
hosts/
  hardware/
inventory/
  machines/
    demo.json
  templates/
    base.json
  pubkeys.json
  deployment.json
  vault.json          # Optional: encrypted passwords, SSH passphrase, WireGuard secrets
  auto-update.json    # Optional: {"enabled": false} to disable nightly flake updates
modules/
  inventory.nix
  ...                 # NixOS .nix modules and optional sibling .json UI schemas
```

## Templates, Machines, and Schema-Driven Forms

### Templates and Machine Overrides

A template in `inventory/templates/<name>.json` defines shared settings reused across a group of hosts (for example, `base`). Machines reference the template by filename without `.json` and override only what differs per host:

| Field | Purpose | Example |
| :--- | :--- | :--- |
| `modules` | Relative paths to `.nix` modules under `modules/` (without `.nix`) | `["net/firewall", "disk-setup/lvm"]` |
| `packages` | Top-level package names resolved from the flake's `nixpkgs` | `["hello", "htop"]` |
| `users` | Account definitions; `authorizedKeys` references key names in `inventory/pubkeys.json` | `{"ops": {"authorizedKeys": ["admin-ed25519"]}}` |
| `mod-<id>` | Option values passed to the matching module's namespace | `{"mod-openssh": {"port": 2222}}` |

Use empty lists (`[]`) for unused `modules` or `packages` and an empty object (`{}`) for unused `users`.

> [!TIP]
> Enabling a module in the Nixson UI automatically sets `enable: true` for modules whose Nix option defaults to off (such as `ext4`, Firewall, Static IPv4 Routes, or WireGuard). Conversely, importing `auto-upgrade` turns unattended upgrades on by default—set `mod-auto-upgrade.enable` to `false` if you want the module imported without automatic activation.

### Module Configuration Schemas

To expose a custom NixOS module as a typed form in the web UI, place a JSON schema file with the same basename alongside its `.nix` file (for example, `openssh.json` next to `openssh.nix`, which declares options under `mod-openssh`):

```json
{
  "port": {
    "type": "port",
    "widget": "number-random",
    "label": "SSH Port",
    "default": 22,
    "min": 1,
    "max": 65535
  }
}
```

When an operator sets **SSH Port** to `2222` in a template or machine view, Nixson writes:

```json
{
  "mod-openssh": {
    "port": 2222
  }
}
```

`openssh.nix` remains the source of truth for Nix option types, defaults, and validation, mapping `mod-openssh.port` to `services.openssh.ports`. Schema definitions support `type`, `widget` (`checkbox`, `text`, `select`, `number-random`, `string-list`, `user-list`, `firewall-ports`, `json`), `label`, `default`, `defaultFrom`, `min`/`max`, `itemType`, and `values`.

## Built-In Operational Features

Beyond editing JSON files, Nixson bundles four fleet-management workflows into the console:

- **Day-0 bootstrap and Day-2 rebuilds**: Install fresh targets over rescue SSH via [nixos-anywhere](04b-nixos-anywhere-comin-and-deploy-landscape.md) using bundled disk layouts (such as `disk-setup/lvm` or [Disko](01-disko.md) layouts when the Disko NixOS module is imported), then rebuild running hosts individually or in batches over SSH. Managed-repository mode also exposes **Upgrade** and **Download new ISO** actions.
- **WireGuard management tunnels**: Provision a WireGuard management peer during initial installation and route subsequent rebuilds over that tunnel. Operators can create, renew, or revoke client peers from a host's WireGuard panel and deploy the updated peer list to activate changes.
- **Encrypted deployment vault**: Configure a vault in **Vault Config** to store selected user passwords, an SSH key passphrase, and WireGuard secrets encrypted in `inventory/vault.json`. Git tracks the encrypted vault file while the SSH private key stays outside Git; a deployment batch can unlock the vault once for all operations in the batch.
- **Standalone module testing**: Run Nixson without `NIX_REPOSITORY` set to iterate on new `.nix` modules and `.json` schemas under `nix/modules/` against a local Compose volume before pushing anything to a live Git remote.

## Running Nixson

Nixson runs on Linux with Docker Engine and Compose v2.

### Quickstart (Sample Data Only)

To explore the UI locally with the bundled `demo` machine and `base` template—without connecting a Git repository—leave `NIX_REPOSITORY` empty and start the quickstart stack:

```bash
docker compose -f compose.quick.yaml up -d --build
```

Open `http://127.0.0.1:5173` to inspect how `demo` inherits from `base`. Edits persist in a local Compose volume; stop and remove containers while keeping volumes with `docker compose -f compose.quick.yaml down`.

### Managed Git Repository Setup

1. **Seed your NixOS flake repository** with the sample inventory and module bundle from a Nixson checkout:

```bash
NIX_CONFIG_REPO=/path/to/your/nixos-config
mkdir -p "$NIX_CONFIG_REPO/inventory/machines" \
         "$NIX_CONFIG_REPO/inventory/templates" \
         "$NIX_CONFIG_REPO/modules"

cp -i nix/inventory/machines/demo.json "$NIX_CONFIG_REPO/inventory/machines/"
cp -i nix/inventory/templates/base.json "$NIX_CONFIG_REPO/inventory/templates/"
cp -i nix/inventory/{pubkeys,deployment}.json "$NIX_CONFIG_REPO/inventory/"
cp -Ri nix/modules/. "$NIX_CONFIG_REPO/modules/"
```

Review the sample files, add your real SSH public key to `inventory/pubkeys.json`, replace the placeholder `demo.example.invalid` target in `inventory/deployment.json`, wire `./modules/inventory.nix` and `specialArgs.machineName` into your `flake.nix`, and push to `main`. To disable the default nightly flake update during initial onboarding, add `inventory/auto-update.json` containing `{"enabled": false}`.

2. **Configure SSH access and `.env`** in the Nixson checkout:

```bash
cp -i .env.sample .env
mkdir -p -m 700 .secrets
ssh-keygen -t ed25519 -a 100 -f .secrets/id_ed25519 -C nixson
```

In `.env`, set `NIX_REPOSITORY` (SSH URL), `NIX_REPOSITORY_KEY=/run/nixson-ssh/id_ed25519`, `NIX_DEPLOYMENT_KEY`, `GIT_USERNAME`, and `GIT_USERMAIL`. Compose mounts `.secrets/` read-only at `/run/nixson-ssh`, and the backend entrypoint copies keys into a private temporary filesystem with mode `0600` for OpenSSH. On rootful Docker without user namespace remapping, grant host UID `0` read/traverse ACLs:

```bash
setfacl -m u:0:--x .secrets
setfacl -m u:0:r-- .secrets/id_ed25519
```

3. **Start the console**:

```bash
docker compose up -d --build
```

Open `http://localhost:5173` and verify the Git server's SSH host key fingerprint before approving it on first checkout.

### Remote Access, OIDC, and Backups

The default Compose file binds ports to loopback only. For shared team access, place the frontend behind an HTTPS reverse proxy (preserving the original `Host` header) and restrict access to trusted administrators. Optional OpenID Connect authentication (such as Keycloak) is enabled via `VITE_OIDC_AUTHORITY`, `VITE_OIDC_CLIENT_ID`, and `VITE_ALLOWED_HOSTS`.

Before taking backups, stop the Nixson stack and archive the Compose volumes (`inventory`, `repository`, `ssh-storage`, and `wireguard-storage`) together with `.env` and `.secrets/`. Store the vault password separately so the backup set can be restored consistently.

## Failure Modes and Operational Caveats

> [!WARNING]
> **Apply** pushes directly to `main`, completed deployments can commit and push local changes, and **Anywhere** can wipe target disks. Always review the inventory diff, target hostname, and disk layout before triggering a deployment.

- **No per-user RBAC in OIDC mode**: Every user admitted through OIDC shares the same Git checkout and full administrator privileges. Treat access to the Nixson frontend as equivalent to root SSH access across the fleet.
- **Unintended nightly flake updates**: Nixson enables nightly flake updates by default unless `inventory/auto-update.json` explicitly sets `{"enabled": false}`. Disable it until your CI checks and rollback procedures are verified.
- **Container key-permission failures**: Replacing a key in `.secrets/` without re-applying the container-root read ACL (`setfacl`) and restarting the backend causes Git clones or SSH deployments to fail with permission errors.
- **Complex structured module options**: Widgets marked as `json` (such as `internalSftpUsers` in `openssh.json`) do not yet have a structured form editor in the UI and must be edited directly in the inventory JSON.

## Related Chapters

- [nixos-anywhere, comin, and the Deploy Landscape](04b-nixos-anywhere-comin-and-deploy-landscape.md) — Comparing push, pull, and Day-0 bootstrap tools across the NixOS ecosystem.
- [Disko](01-disko.md) — Declarative disk partitioning used alongside `nixos-anywhere` layouts.
- [Shared modules](05-shared-modules.md) — Structuring reusable fleet-wide NixOS modules and option contracts.
- [Colmena](04-colmena.md) — CLI-first parallel hive evaluation and tag-based fleet deployments.
- [Clan and nix-darwin Hybrid Fleets](17-clan-and-nix-darwin-hybrid-fleets.md) — Alternative inventory, secret-generation (`vars`), and mesh-VPN framework for NixOS and macOS fleets.
- [Auto-upgrade](14-auto-upgrade.md) — Unattended system upgrades and safe scheduling policies.

## Additional Resources

- [Nixson on GitHub](https://github.com/trexpert/nixson) — Primary repository, documentation (`docs/`), issues, and security reporting.
- [Nixson on Codeberg](https://codeberg.org/trexpert/nixson) — Official Codeberg repository mirror.
