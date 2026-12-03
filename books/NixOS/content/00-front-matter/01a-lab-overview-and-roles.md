---
title: 'Lab 0 — Overview: roles before the Why Nix exists chapter'
---
# Lab 0 — Overview: roles before the Why Nix exists chapter

Understanding Nix concepts in isolation is slower than testing derivations, closures, and atomic rollbacks against live hosts. Separating the lab into explicit operational roles prevents mixing workstation secrets, build caches, and target host state on a single machine.

![Single-server KVM and container lab topology showing workstation, NixOS dev/builder VM, binary cache, and target nodes](../../images/nix-lab-single-server.svg)

## Lab role separation

| Role | Primary responsibility | Key tools | Network exposure |
| :--- | :--- | :--- | :--- |
| Operator workstation | Edits flakes, manages `git` and `flake.lock`, holds `age`/SSH keys | `git`, `nix`, `sops`, `deploy-rs` | Outbound SSH to builder and targets |
| Hypervisor / Host | Runs KVM guests and `systemd-nspawn` containers on isolated bridge | `libvirtd`, `qemu`, `nftables` | Bridge gateway (`10.77.0.1/24`) |
| Dev & Builder VM | Evaluates NixOS closures, builds QEMU test VMs, serves binary cache | `nix-daemon`, `harmonia`, `nom` | Listens on cache port (`5000`) and SSH (`22`) |
| Target node(s) | Minimal NixOS hosts receiving atomic activations and rollbacks | `systemd`, `sshd`, `disko` | SSH from operator; pulls from local cache |

Separating the **Operator workstation** from the **Dev & Builder VM** mirrors production CI/CD pipelines: the operator commits and signs changes, the builder compiles closures and populates the cache, and target nodes fetch signed store paths without running compilers locally.

## Network and storage boundaries

All lab nodes communicate over a dedicated virtual bridge (`virbr-nixlab`, subnet `10.77.0.0/24`) with static DHCP leases so hostnames resolve deterministically:

```text
10.77.0.1    hypervisor     Bridge gateway & host NAT
10.77.0.10   nix-dev        NixOS dev & remote builder + Harmonia cache (:5000)
10.77.0.20   nix-target-01  Primary NixOS target VM (disko + sops-nix)
10.77.0.21   nix-target-02  Secondary NixOS target / container host
```

> [!IMPORTANT]
> Never mount the host's `/nix/store` read-write into a guest VM, and never share `/etc/nixos` via `virtiofs` for production-like tests. Deployments should cross the network boundary via `nix copy`, a binary cache, or `deploy-rs` over SSH.

## Security and secret boundaries

Flake evaluation copies the entire git-tracked repository directory into `/nix/store`, which is world-readable (`0444` / `0555`) to every local user on the machine.

1. **Public configuration**: `flake.nix`, `flake.lock`, hardware configurations, and NixOS modules live in git.
2. **Encrypted secrets**: Credentials, TLS keys, and API tokens are encrypted at rest with `sops` (`age` keys) or `agenix` before staging in git.
3. **Runtime decryption**: Only the target host's SSH host key or dedicated `/var/lib/sops-nix/key.txt` decrypts secrets into a `tmpfs` mount (`/run/secrets/`) during activation.

> [!CAUTION]
> Committing a plaintext `.env` file or private SSH key into a git-tracked flake repository exposes it in `/nix/store` immediately on the next `nix eval` or `nix build`, even if the file is later deleted from git history.

## Common lab setup failure modes

| Symptom | Cause | Resolution |
| :--- | :--- | :--- |
| `nix flake update` fails with TLS errors inside VM | Guest clock drift after host suspend/resume | Enable `services.timesyncd.enable = true` (or `chrony`) on all guests |
| Target VM cannot reach `nix-dev:5000` cache | Host firewall (`firewalld`/`nftables`) blocks intra-bridge traffic | Allow `tcp/5000` on `virbr-nixlab` or bind Harmonia inside the guest subnet |
| `ENOSPC` during `nixos-rebuild` | Thin-provisioned qcow2 root disk under 30 GB | Allocate at least 60 GB virtual disk for `nix-dev` and enable `nix.gc.automatic` |
| Slow builds on target VMs | Target ignores local cache and compiles from source | Add `http://10.77.0.10:5000` to `nix.settings.substituters` and configure `trusted-public-keys` |

## Choosing a lab profile

Select the setup guide that matches your hardware:

- [Lab 0A — Single-Server KVM and Containers](01b-lab-journey-single-server.md): Full multi-node lab on one Linux host (32 GB+ RAM recommended).
- [Lab 0B — NixOS Development Machine](01c-lab-nixos-dev-machine.md): Workstation already running NixOS natively.
- [Lab 0C — HP EliteBook 2570p Profile](01d-lab-elitebook-2570p.md): Resource-tuned profile for 16 GB RAM and 4-thread CPUs.
- [Lab Operations Cheatsheet](01e-lab-ops-cheatsheet.md): Day-2 commands for snapshots, SSH, and store cleanup.
