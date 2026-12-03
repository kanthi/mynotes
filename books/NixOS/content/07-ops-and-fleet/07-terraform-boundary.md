---
title: Terraform boundary
---

# Terraform boundary

Terraform and OpenTofu manage cloud control-plane APIs—VPCs, subnets, security groups, DNS records, IAM policies, block volumes, and VM instances—whereas NixOS manages everything inside the operating system boundary. Blurring that boundary by running `nixos-rebuild` inside `remote-exec` provisioners or mutating `/etc/nixos` through `cloud-init` shell scripts creates fragile state synchronization bugs. Defining a strict handoff contract keeps both tools deterministic.

## Responsibility Split

Each tool has a clear domain of authority:

| Layer | Owner | Examples |
| :--- | :--- | :--- |
| Cloud network & DNS | Terraform / OpenTofu | VPCs, subnets, NAT gateways, Route53 / Cloudflare records, load balancers |
| Compute & storage lifecycle | Terraform / OpenTofu | VM instances, attached EBS/Ceph volumes, IAM instance profiles, KMS keys |
| Partitioning & filesystems | NixOS ([disko](01-disko.md)) | GPT tables, LUKS encryption, ZFS/Btrfs/ext4 layouts |
| OS & service configuration | NixOS | Kernel sysctls, `systemd` units, packages, local `nftables`, users |
| Day-2 OS convergence | NixOS fleet tool | [deploy-rs](03-deploy-rs.md), [colmena](04-colmena.md), or `comin` |

> [!IMPORTANT]
> Never manage the same resource in both places. For example, let Terraform own cloud security groups (macro-level ingress/egress between subnets) and let NixOS own host-level `nftables` (micro-level port binding and loopback isolation), or export Terraform's subnet CIDRs as JSON for NixOS to consume.

## Clean Handoff Patterns

Two production patterns cleanly connect Terraform/OpenTofu to NixOS without `remote-exec` drift.

### Pattern 1: Pre-Built Image + Metadata Handoff

Build an immutable cloud image with [nixos-generators](06-images-generators.md) in CI, upload it to AWS/GCP/Proxmox, and pass the resulting image ID to Terraform. Terraform provisions the VM from that image and passes only non-secret instance facts (`hostname`, `role`, `private_ip`) via cloud-init user-data or instance metadata tags. Once booted, Day-2 updates flow through `comin` or `colmena`, never through Terraform.

### Pattern 2: OpenTofu + `nixos-anywhere` Bootstrap

For bare-metal providers or VPS clouds without custom NixOS images (such as Hetzner Cloud or Equinix Metal), OpenTofu provisions the server and network, then hands the IP address to the `nixos-anywhere` Terraform module to install NixOS over SSH on initial creation:

```hcl
# infra/main.tf
terraform {
  required_providers {
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "~> 1.49"
    }
  }
}

resource "hcloud_server" "app" {
  name        = "app-01"
  server_type = "cpx21"
  image       = "debian-12" # Temporary OS pivoted away via kexec
  location    = "fsn1"
  ssh_keys    = [var.bootstrap_ssh_key_id]
}

module "nixos_install" {
  source = "github.com/nix-community/nixos-anywhere//terraform/all-in-one"

  nixos_system_attr      = "${path.module}/..#nixosConfigurations.app-01.config.system.build.toplevel"
  nixos_partitioner_attr = "${path.module}/..#nixosConfigurations.app-01.config.system.build.diskoScript"
  target_host            = hcloud_server.app.ipv4_address
  instance_id            = hcloud_server.app.id

  # Trigger bootstrap only when the VM instance itself is recreated
  install_user = "root"
}
```

Binding `instance_id = hcloud_server.app.id` ensures `nixos-anywhere` runs only when Terraform creates or replaces the VM. Subsequent OS updates are deployed with `colmena` or `deploy-rs` rather than `tofu apply`.

## Passing Infrastructure Facts to NixOS

Instead of hardcoding cloud-assigned IPs, bucket names, or volume IDs in two places, export them from OpenTofu as a committed JSON file and read it with `builtins.fromJSON`:

```bash
tofu output -json > hosts/app-01/infra-facts.json
```

Consume those facts cleanly in NixOS:

```nix
# hosts/app-01/configuration.nix
{ ... }:
let
  facts = builtins.fromJSON (builtins.readFile ./infra-facts.json);
in
{
  networking.hostName = "app-01";
  services.caddy.virtualHosts."${facts.app_fqdn.value}".extraConfig = ''
    reverse_proxy 127.0.0.1:8080
  '';
}
```

## Secret Handoff Without State-File Leakage

Passing database passwords or TLS private keys from Terraform variables into NixOS evaluation leaks those secrets in two places simultaneously: `terraform.tfstate` (stored in plaintext inside the state JSON) and `/nix/store` (world-readable on the target host).

Keep secrets out of both stores:

1. **Cloud KMS / IAM**: Terraform creates a KMS key and attaches an IAM role or workload identity to the VM; a NixOS `systemd` service fetches and decrypts secrets at boot.
2. **Encrypted `sops` / `agenix` bootstrap**: Terraform injects only a public `age` recipient key or provisions an ephemeral bootstrap key via `extra_files` outside `/nix/store`, while the encrypted `.yaml` or `.age` payloads live in Git.

## Failure Modes

### Out-of-Band `nixos-rebuild` Fighting Terraform Triggers

If a Terraform module triggers `nixos-rebuild` whenever a `.nix` file hash changes, running `colmena` or `deploy-rs` out-of-band causes `tofu plan` to attempt reverting the host on the next infrastructure run.

**Mitigation**: Scope Terraform's `nixos-anywhere` trigger strictly to `instance_id` (VM creation/replacement), and disable `nixos-rebuild` inside Terraform once Day-0 provisioning is complete.

### Host Key Mismatch After VM Replacement

When Terraform destroys and recreates a VM at the same Elastic IP or DNS name, `nixos-anywhere` generates or installs a new SSH host key, causing subsequent `deploy-rs` or `colmena` runs to fail host-key verification.

**Mitigation**: Either preserve the host's SSH identity via `--extra-files` from a secrets manager during bootstrap, or update `known_hosts` automatically as part of your replacement pipeline.

### Secrets Embedded in `infra-facts.json`

Running `tofu output -json > infra-facts.json` when Terraform outputs include `sensitive = true` values writes plaintext credentials into your Git repository and `/nix/store`.

**Mitigation**: Keep `infra-facts.json` strictly limited to non-secret topology metadata (IPs, FQDNs, region names, disk device IDs) and fail CI if any sensitive output is serialized into Nix inputs.
