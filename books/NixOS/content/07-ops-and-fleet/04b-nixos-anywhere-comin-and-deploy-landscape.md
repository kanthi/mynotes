---
title: nixos-anywhere, comin, and the NixOS Deployment Landscape
---

# nixos-anywhere, comin, and the NixOS Deployment Landscape

**Goal:** Understand the rest of the modern NixOS provisioning and deployment ecosystem—specifically **`nixos-anywhere`** for Day 0 bare-metal/VPS bootstrap and **`comin`** for Day 2 pull-based GitOps—and use a clear decision matrix to pick (and combine) the right tools across `nixos-rebuild-ng`, `deploy-rs`, `Colmena`, `nixos-anywhere`, `comin`, and `Clan`. Hosts pin **NixOS 26.05**.

> [!NOTE]
> No single NixOS deploy tool solves every lifecycle phase. Most mature fleets **compose** two tools: a **Day 0 provisioner** (`nixos-anywhere` + `disko`) to turn a blank Linux box into NixOS, and a **Day 2 deployment model** (push via `deploy-rs` or `Colmena`, pull via `comin`, or P2P mesh via `Clan`).

---

## Why the landscape splits into Day 0 and Day 2

Push-over-SSH tools like [`deploy-rs`](03b-deploy-rs-2026-and-app-profiles.md) and [`Colmena`](04-colmena.md) assume two things are already true:

1. The target machine is **already running NixOS** with partitioned disks and a Nix store.
2. Your deployer workstation or CI runner can **initiate inbound SSH** to the target.

Those assumptions break in two common situations:

- **Day 0 bare metal / cloud VPS:** Your provider hands you a Debian/Ubuntu box or rescue ISO, not NixOS. That is what **`nixos-anywhere`** solves.
- **NAT, edge devices, and laptops:** The target is behind CGNAT, a home router, or sleeps in a backpack with no inbound SSH port. That is what **`comin`** (pull-based GitOps) solves.

![NixOS Provisioning and Deployment Landscape](../../images/diagram-nix-deploy-landscape.svg)

---

## Part 1 — `nixos-anywhere`: Day 0 provisioning over SSH

[`nixos-anywhere`](https://github.com/nix-community/nixos-anywhere) ([NixOS Wiki](https://wiki.nixos.org/wiki/Nixos-anywhere)) installs NixOS onto almost any remote machine reachable over SSH—bare metal, rescue mode, cloud VPSes, or LAN VMs—without uploading custom ISOs or clicking through a vendor console.

### How `nixos-anywhere` works under the hood

1. **Connect over SSH** to the existing Linux OS (Debian, Ubuntu, Fedora, or a provider rescue environment) with at least **1 GB of RAM**.
2. **`kexec` into a RAM-based NixOS installer:** `nixos-anywhere` uploads a minimal NixOS `kexec` image and boots into it in memory, detaching the old root disk.
3. **Partition & format declaratively with `disko`:** It runs your host's [`disko`](01-disko.md) script to format, partition, encrypt (LUKS), and mount filesystems cleanly.
4. **Install NixOS and inject extra files:** It copies the NixOS system closure, injects optional `--extra-files` (such as pre-generated host decryption material for `sops-nix`/`agenix`), installs the bootloader, and reboots into your new NixOS system.

### Step 1: Dry-run in a local QEMU VM first (`--vm-test`)

Before provisioning a real server, `nixos-anywhere` can run the exact same `disko` + `nixos-install` flow inside a disposable local QEMU VM to prove your flake boots cleanly:

```bash
nix run github:nix-community/nixos-anywhere -- \
  --flake .#edge-01 \
  --vm-test
```

### Step 2: Provision a real server with `--extra-files`

A classic Day 0 requirement is seeding host decryption material before first boot so `sops-nix` or `agenix` can decrypt secrets immediately. Stage the target directory layout locally with `0600` permissions on secret files and pass `--extra-files`:

```bash
nix run github:nix-community/nixos-anywhere -- \
  --flake .#edge-01 \
  --extra-files ./staging/edge-01 \
  --generate-hardware-config nixos-generate-config ./hosts/edge-01/hardware-configuration.nix \
  --target-host "admin@${TARGET_HOST}"
```

Once the server reboots into NixOS, hand Day 2 updates off to `deploy-rs`, `Colmena`, or `comin`.

### Step 3: Pairing with OpenTofu / Terraform

If you provision cloud instances with OpenTofu or Terraform (see [Terraform boundary](07-terraform-boundary.md)), `nixos-anywhere` publishes an official [`all-in-one` Terraform module](https://github.com/nix-community/nixos-anywhere/blob/main/terraform/all-in-one.md) so a single `tofu apply` creates the VM and immediately installs NixOS onto it:

```hcl
module "deploy_edge_01" {
  source = "github.com/nix-community/nixos-anywhere//terraform/all-in-one"

  nixos_system_attr      = ".#nixosConfigurations.edge-01.config.system.build.toplevel"
  nixos_partitioner_attr = ".#nixosConfigurations.edge-01.config.system.build.diskoScript"
  target_host            = hcloud_server.edge_01.ipv4_address
  instance_id            = hcloud_server.edge_01.id
}
```

---

## Part 2 — `comin`: Pull-based GitOps for NixOS and `nix-darwin`

[`comin`](https://github.com/nlewo/comin) is a lightweight Go daemon that turns NixOS (and `nix-darwin`) machines into **pull-based GitOps nodes**—conceptually similar to Flux or Argo CD, but directly for the host operating system.

Instead of pushing closures over SSH from a laptop or CI runner, every host runs `comin`, polls one or more Git repositories on a timer (for example, every 60 seconds), builds the flake output matching its hostname, and switches to the new generation automatically.

### Why `comin` matters for real fleets

- **Zero inbound SSH required:** Edge boxes behind CGNAT, IoT/kiosk appliances, and roaming laptops pull updates whenever they have outbound HTTPS/SSH to Git.
- **No single point of failure:** Configure multiple Git remotes (for example, primary plus mirror); if one forge is down, hosts still converge from the other.
- **Cryptographic commit verification:** Configure `gpgPublicKeyPaths` or SSH allowed signers so hosts refuse to deploy any commit not signed by an authorized operator—even if a Git forge account is compromised.
- **Dedicated `testing` branch:** Push experimental changes to a host's `testing` branch; `comin` activates them via `test` (not written to the bootloader) so a reboot cleanly reverts to `main`.
- **Observability built in:** Exposes a Prometheus metrics endpoint tracking fetch errors, build status, and currently deployed Git SHA across the fleet.

### Worked NixOS configuration for `comin`

Add `comin` to your `flake.nix` inputs and import `comin.nixosModules.comin` on the target host:

```nix
{ config, pkgs, ... }:
{
  services.comin = {
    enable = true;

    # Matches .#nixosConfigurations.<hostname> in your flake
    hostname = "edge-01";

    remotes = [
      {
        name = "origin";
        url = config.myFleet.primaryGitUrl;
        branches = {
          main.name = "main";
          # Optional: push risky changes here first; activates with `test`
          testing.name = "testing-edge-01";
        };
        poller.period = 60; # seconds
      }
      {
        name = "mirror";
        url = config.myFleet.mirrorGitUrl;
        branches.main.name = "main";
        poller.period = 120;
      }
    ];

    # Optional: require signed commits before activating
    gpgPublicKeyPaths = [ ./keys/release-signing-pubkey.gpg ];

    # Expose Prometheus metrics on the internal VPN interface
    exporter = {
      listen_address = config.myFleet.vpnAddress;
      port = 4242;
    };
  };
}
```

### Operating `comin` on a host

```bash
# Inspect current deployment SHA, last fetch time, and any build error
comin status

# Force an immediate Git fetch + evaluation without waiting for the poller
sudo comin fetch

# Suspend automatic deployments during an incident
sudo comin suspend
sudo comin resume
```

> [!TIP]
> Compare `comin` with built-in [`system.autoUpgrade`](14-auto-upgrade.md): `system.autoUpgrade` is a simple systemd timer around `nixos-rebuild`, whereas `comin` adds multi-remote redundancy, commit signature verification, `testing` branches, Prometheus metrics, and `comin suspend`/`status` operational controls.

---

## Part 3 — Complete NixOS deployment tool decision matrix

Use this matrix to choose the right tool—or pair of tools—for your fleet shape.

| Tool | Lifecycle stage | Transport model | Automatic rollback | Multi-profile (non-system) | Built-in secrets | Fleet parallelism & selection | Best fit |
|------|-----------------|-----------------|--------------------|----------------------------|------------------|-------------------------------|----------|
| **`nixos-rebuild-ng`** | Day 2 | Push (SSH) or local | No (manual generation switch) | No (system only) | None (use `sops-nix`/`agenix`) | Single host | 1–2 hosts, zero extra dependencies |
| **[`deploy-rs`](03b-deploy-rs-2026-and-app-profiles.md)** | Day 2 | Push (SSH) | **Yes** (`autoRollback` + `magicRollback` + custom checks) | **Yes** (app, user, HM profiles) | None (use `sops-nix`/`agenix`) | `--groups`, parallel `remoteBuild` | 1–20 hosts where SSH lockout protection or independent app profiles matter |
| **[`Colmena`](04-colmena.md)** | Day 2 | Push (SSH) | No (use `--on @canary` + `apply test`) | No (NixOS system only) | **Yes** (`deployment.keys` -> `/run/keys`) | High: `--on @tag`, globs, `-p N`, `colmena exec` | Medium-to-large server fleets with role tags and parallel ops |
| **[`nixos-anywhere`](https://github.com/nix-community/nixos-anywhere)** | **Day 0** (bootstrap) | Push (SSH -> `kexec`) | N/A (provisions fresh disks) | No | `--extra-files` key injection | Single host (or loop / OpenTofu) | Turning any Linux VPS, bare-metal box, or VM into NixOS via `disko` |
| **[`comin`](https://github.com/nlewo/comin)** | Day 2 | **Pull (GitOps)** | Testing branch reverts on reboot | No (system / `nix-darwin`) | None (host decrypts `sops-nix`/`agenix`) | Fleet-wide autonomous convergence | NAT/edge appliances, roaming laptops, zero-inbound-SSH fleets |
| **[`Clan`](17-clan-and-nix-darwin-hybrid-fleets.md)** | Day 0 + Day 2 | Push over P2P mesh (wraps `nixos-anywhere`) | Manual / service-level | System + `nix-darwin` | **Yes** (`vars` generator & sharing) | Inventory roles & machines | Self-hosted P2P VPN fleets and hybrid NixOS + macOS teams |

---

## Part 4 — Four proven production stacks

Instead of trying to force one tool to do everything, pick one of these four tested combinations:

1. **Small production / VPS fleet (1–15 hosts, high lockout risk):**
   - Day 0: `nixos-anywhere` + `disko` (with `--extra-files` for host decryption material).
   - Day 2: **`deploy-rs`** with `autoRollback`, `magicRollback`, and HTTP `/healthz` checks + `sops-nix`.
2. **Medium-to-large server fleet (15–200+ hosts, role-based):**
   - Day 0: `nixos-anywhere` + `disko` (driven by OpenTofu `all-in-one` module).
   - Day 2: **`Colmena`** with `@canary` / `@web` / `@db` tags, binary cache (Attic/Harmonia), and `sops-nix` (plus `deployment.keys` for memory-only tokens).
3. **Edge appliances, homelabs behind CGNAT, and developer laptops:**
   - Day 0: `nixos-anywhere` or custom installer ISO (`nixos-generators`).
   - Day 2: **`comin`** polling signed commits from Git + binary cache so low-powered edge devices download pre-built store paths instead of compiling locally.
4. **Hybrid Linux + macOS self-hosted mesh:**
   - Day 0 + Day 2: **[`Clan`](17-clan-and-nix-darwin-hybrid-fleets.md)** for unified inventory, WireGuard mesh, and automated `vars` secret generation.

---

## Lab — test `nixos-anywhere` and `comin` safely

Suggested notes: `~/lab/nixos/ops/deploy-landscape`

### Step 1 — Run a zero-risk `nixos-anywhere` VM test

Pick a host in your flake that includes a `disko` layout and run:

```bash
nix run github:nix-community/nixos-anywhere -- \
  --flake .#lab-vm-1 \
  --vm-test
```

Confirm the VM partitions its virtual disk, completes `nixos-install`, and boots to a login prompt.

### Step 2 — Practice `--extra-files` staging

Prepare a disposable staging directory mirroring your host's expected secret path with `0600` permissions, and script the `nixos-anywhere` command you would run against a cloud VPS.

### Step 3 — Enable `comin` on one disposable VM

Add `services.comin` pointing at a test branch of your flake repository, push a harmless change (such as adding a package or `/etc/motd` line), and watch `comin status` converge without running any SSH push command.

### Step 4 — Lock in your fleet's Day 0 + Day 2 architecture

Write a short ADR (Architecture Decision Record) choosing your Day 0 provisioner and Day 2 deploy tool, citing the exact reason (rollback safety, tag parallelism, NAT/pull convergence, or P2P mesh).

---

## Common gotchas

| Symptom / mistake | What to do |
|-------------------|------------|
| `nixos-anywhere` fails during `kexec` on a 512 MB VPS | Target needs at least 1 GB RAM for the RAM-based installer; resize temporarily or use a minimal rescue image |
| `nixos-anywhere` boots but `sops-nix` fails to decrypt secrets | Inject the host's pre-generated decryption material with `--extra-files` (mode `0600`) |
| `comin` pegs CPU on small edge devices | Build closures in CI and push to a binary cache (Cachix/Attic/Harmonia) so `comin` substitutes instead of compiling |
| `comin` pulls an unreviewed commit to production | Point `main` at a protected release branch and enable `gpgPublicKeyPaths` signature verification |
| Mixing `deploy-rs`, `Colmena`, and `comin` on the same host | Pick **one** Day 2 owner per host so a pull daemon does not overwrite a manual push mid-incident |

---

## Checkpoint

- [ ] `nixos-anywhere --vm-test` passed on a `disko`-backed flake host
- [ ] `--extra-files` secret bootstrap workflow documented
- [ ] `comin` pull-based GitOps model understood (multi-remote, signed commits, `testing` branch)
- [ ] Written Day 0 + Day 2 tool selection matching your fleet constraints

### References

- [`nixos-anywhere` GitHub Repository](https://github.com/nix-community/nixos-anywhere) — CLI flags, `kexec` flow, and `--vm-test`
- [NixOS Wiki: `nixos-anywhere`](https://wiki.nixos.org/wiki/Nixos-anywhere) — architecture notes and provider caveats
- [`nixos-anywhere` Terraform `all-in-one` Module](https://github.com/nix-community/nixos-anywhere/blob/main/terraform/all-in-one.md) — OpenTofu/Terraform integration
- [`comin` GitHub Repository](https://github.com/nlewo/comin) — NixOS / `nix-darwin` pull-based GitOps daemon, signed commits, and Prometheus exporter
- Related chapters: [`deploy-rs` 1.0 & 4-layer rollback](03b-deploy-rs-2026-and-app-profiles.md), [`Colmena`](04-colmena.md), [`system.autoUpgrade`](14-auto-upgrade.md), and [`Clan` & `nix-darwin` hybrid fleets](17-clan-and-nix-darwin-hybrid-fleets.md)
