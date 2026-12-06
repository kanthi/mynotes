---
title: Multi-Cloud Deployment Patterns
---

# Multi-Cloud Deployment Patterns

Multi-cloud architectures fail most often not from hypervisor differences, but from configuration drift between providers: divergent OS packages, inconsistent firewall rules, and incompatible deployment pipelines per cloud. NixOS eliminates OS-level drift by compiling every host's closure from a single flake, isolating cloud-specific hardware and metadata plumbing into thin provider modules while sharing identical application, security, and observability profiles across AWS, GCP, Azure, and bare-metal providers.

## Composing Provider-Agnostic Host Profiles

Structure `flake.nix` around a strict separation between **roles** (what the machine runs) and **providers** (where the machine boots). A role module never imports cloud-specific kernel parameters or metadata agents; a provider module never configures application services.

```text
flake.nix
├── modules/
│   ├── roles/
│   │   ├── base.nix          # Hardening, SSH, nix settings, Prometheus node_exporter
│   │   ├── ingress-proxy.nix # Caddy/Envoy, BGP/Anycast or Tailscale exit
│   │   └── k8s-worker.nix    # containerd, kubelet, kernel sysctls
│   └── providers/
│       ├── aws-ec2.nix       # amazon-image.nix, ENA/NVMe, IMDSv2
│       ├── gcp-ce.nix        # google-compute-image.nix, google-guest-agent
│       └── hetzner.nix       # qemu-guest.nix, disko GPT/UEFI
└── hosts/
    ├── edge-aws-use1/default.nix
    ├── edge-gcp-usw1/default.nix
    └── edge-hetzner-fsn1/default.nix
```

Each host entry point composes one provider module, one or more role modules, and host-specific identity metadata:

```nix
# hosts/edge-aws-use1/default.nix
{ ... }:
{
  imports = [
    ../../modules/providers/aws-ec2.nix
    ../../modules/roles/base.nix
    ../../modules/roles/ingress-proxy.nix
  ];

  networking.hostName = "edge-aws-use1";
  myOrg.mesh.overlayIp = "100.64.10.11";
  myOrg.mesh.region = "us-east-1";
}
```

```nix
# hosts/edge-hetzner-fsn1/default.nix
{ ... }:
{
  imports = [
    ../../modules/providers/hetzner.nix
    ../../modules/roles/base.nix
    ../../modules/roles/ingress-proxy.nix
  ];

  networking.hostName = "edge-hetzner-fsn1";
  myOrg.mesh.overlayIp = "100.64.20.11";
  myOrg.mesh.region = "fsn1";
}
```

Because both hosts evaluate against the exact same `nixpkgs` pin in `flake.lock`, `edge-aws-use1` and `edge-hetzner-fsn1` run bit-for-bit identical userland binaries, TLS libraries, and `systemd` unit definitions.

## OpenTofu-to-NixOS Handoff Patterns

In multi-cloud deployments, OpenTofu owns cloud primitives (VPCs, subnets, security groups, load balancers, DNS records, block volumes) while NixOS owns everything inside the guest OS. Three handoff patterns connect them cleanly:

1. **Pre-baked Image IDs**: CI builds `amazonImage` / `googleComputeImage` / `azureImage`, uploads them, and writes a `manifest.json` (or outputs AMI/image IDs) consumed by OpenTofu `variables`. Best for autoscaling groups where instances must boot ready to serve without waiting for `nixos-rebuild`.
2. **Generic Base Image + `nixos-anywhere`**: OpenTofu provisions an instance from a stock Ubuntu/Debian or minimal NixOS image and passes its public IP via `terraform output -json` to `nixos-anywhere`. Best for stateful pets (databases, ingress nodes) across heterogeneous providers like Hetzner + AWS.
3. **Pull-on-Boot via Binary Cache**: A minimal NixOS image boots with a `systemd` oneshot that fetches the host closure from a shared binary cache (`attic` or S3-backed cache) and runs `nixos-rebuild switch --flake ...`.

> [!TIP]
> Avoid `remote-exec` provisioners inside OpenTofu `.tf` files for NixOS deployments. Keep OpenTofu pure to cloud API state, export `outputs` as JSON, and trigger `nixos-anywhere` or `colmena` as a separate pipeline stage. That prevents partial OS failures from tainting OpenTofu state.

## Cross-Cloud Overlay Networking and MTU Discipline

Cloud VPC peering across different vendors (AWS Transit Gateway to GCP Cloud Router) requires redundant IPSec tunnels, BGP ASNs, and per-GB egress charges for control-plane chatter. A WireGuard-based overlay mesh (managed declaratively via `networking.wireguard` or Tailscale/Headscale) decouples node-to-node communication from underlying cloud VPC topologies.

```nix
# modules/roles/mesh-wireguard.nix
{ config, lib, ... }:
let
  cfg = config.myOrg.mesh;
in
{
  options.myOrg.mesh = {
    overlayIp = lib.mkOption { type = lib.types.str; };
    region = lib.mkOption { type = lib.types.str; };
  };

  config = {
    networking.wireguard.interfaces.wg0 = {
      ips = [ "${cfg.overlayIp}/16" ];
      listenPort = 51820;
      privateKeyFile = config.sops.secrets."wireguard/private_key".path;
      # Clamp MTU below 1500 (AWS/GCP default) and 1450 (Azure/tunnelled networks)
      mtu = 1380;
      peers = [
        {
          publicKey = "PEER_PUBLIC_KEY_BASE64=";
          allowedIPs = [ "100.64.0.0/16" ];
          endpoint = "edge-hetzner-fsn1.example.net:51820";
          persistentKeepalive = 25;
        }
      ];
    };

    networking.firewall.allowedUDPPorts = [ 51820 ];
  };
}
```

> [!WARNING]
> Asymmetric MTU blackholing is the #1 silent failure in multi-cloud overlays. Azure VMs often enforce a 1400–1450 byte path MTU across VNet gateways, while AWS VPCs default to 1500 or 9001. Setting `mtu = 1380` on `wg0` (or `1280` when IPv6 outer encapsulation is used) prevents fragmented TLS handshakes and stalled `nix copy` transfers over the mesh.

## Portable Secrets Distribution Across Clouds

Relying on cloud-specific secret managers (AWS Secrets Manager, GCP Secret Manager, Azure Key Vault) forces every role module to carry vendor SDKs and IAM glue. Instead, encrypt secrets in Git using `sops-nix` or `agenix` with host-derived `ssh_to_age` keys, or use a hybrid approach where each cloud's KMS only unseals a single bootstrap key.

- **Static / Git-encrypted (`sops-nix`)**: Zero external runtime dependency; works identically on AWS, GCP, Hetzner, and on-prem Proxmox. Ideal for WireGuard keys, TLS origin certificates, and database passwords.
- **Dynamic / Short-lived (`vault` / OpenBao + SPIFFE)**: Used for rotating database credentials and cloud API tokens across clouds without storing long-lived secrets in Git.

## Binary Cache Placement and Egress Cost Control

Running `nix build` or pulling closures directly from `cache.nixos.org` across dozens of cloud VMs wastes bandwidth and risks rate limits. Worse, serving a single central binary cache from AWS `us-east-1` to GCP and Hetzner triggers AWS internet egress charges ($0.09/GB).

To control cost and latency:
1. Build all host closures once in CI (on x86_64 and aarch64 builders) and push to a single S3-compatible object store with cheap/zero egress (such as Cloudflare R2 or Backblaze B2) or run a regional pull-through cache (`attic` or `harmonia` + Nginx caching proxy) in each cloud region.
2. Push pre-built closures from CI to target hosts over SSH/overlay only for changed store paths (`colmena apply` or `deploy-rs`), which transfers only the delta rather than pulling full closures.

## Failure Modes and Mitigation

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Provider-specific module breaks another cloud | Importing `amazon-image.nix` in a shared `roles/base.nix` | Enforce `modules/providers/*` vs `modules/roles/*` separation in flake checks |
| Split-brain DNS during cloud failover | Long TTLs on cloud DNS records (`300s+`) | Keep failover DNS TTLs at `30s`, driven by active health checks |
| Asymmetric routing drops mesh traffic | Cloud security groups block UDP 51820 or stateful NAT expires | Enable `persistentKeepalive = 25` and open UDP 51820 symmetrically |
| `nix-build` OOM on small multi-cloud instances | Evaluating/building large closures on 1 GB RAM edge VMs | Build on CI/dedicated builders; deploy closures via `colmena` (`--build-on-target` disabled) |

## Tailscale enrollment as part of host provisioning

A fleet workflow can provision a VM, install a NixOS generation, and enroll the host into a private tailnet. Treat the enrollment credential as a secret with a narrow scope and short lifetime; do not embed it in a public flake, image, or Terraform state. Make machine identity and tag policy explicit so a replacement VM does not silently inherit an overly broad access role. Verify the node's routes and access controls after enrollment, and provide a revocation path for decommissioned hosts. Example: [Terraform-driven NixOS tailnet enrollment](https://xeiaso.net/blog/nix-flakes-terraform/).

### Private PaaS architecture as a composition of NixOS services

A private platform can be assembled from small NixOS nodes rather than treated as one opaque control plane. One example project combines declarative host configuration with a lightweight cluster control plane, etcd-backed state, an encrypted WireGuard overlay, HAProxy routing, and Podman for OCI applications. It separates machine provisioning from application modules, which makes the service layer easier to test and move between Hetzner Cloud and self-hosted servers.

The durable design lessons are to make provider choice explicit, keep node and application configuration separate, and operate a private package cache and container registry close to the cluster. Record operational gaps as part of the threat model: project documentation identified encryption at rest and secret rotation as unfinished work, and the implementation's maturity and compatibility are project-specific. Review the current code and maintenance status before adopting any particular platform implementation.

Example implementation: [nix-infra](https://github.com/jhsware/nix-infra).

