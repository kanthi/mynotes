---
title: Services and security patterns
---

# Services and security patterns

Running production services on NixOS shifts security from ad-hoc host hardening scripts to declarative system boundaries: secrets never enter the world-readable `/nix/store`, every systemd unit runs with explicit kernel and filesystem confinement, network ingress is filtered at the `nftables` and TLS boundary, and software supply-chain exposure is tracked across generations.

## Chapters in this part

| Chapter | Focus |
| :--- | :--- |
| [The secrets problem](01-secrets-problem.md) | Why `/nix/store` cannot hold secrets and how runtime injection works |
| [sops-nix](02-sops-nix.md) | Encrypting YAML/JSON/dotenv secrets with SOPS, `age`, and SSH host keys |
| [agenix](03-agenix.md) | Minimalist `age`-encrypted secret files decrypted at activation time |
| [Secrets: sops-nix vs agenix](03b-secrets-sops-vs-agenix.md) | Choosing between SOPS structured files and agenix per-secret files |
| [Vault integration](03c-vault-integration.md) | Dynamic, short-lived secrets with HashiCorp Vault / OpenBao |
| [Service hardening](04-hardening.md) | `systemd` sandboxing (`DynamicUser`, `ProtectSystem`, seccomp, capabilities) |
| [Firewall discipline](05-firewall-discipline.md) | Declarative `nftables`, interface-scoped rules, and egress hygiene |
| [Internet routing with BIRD BGP](05b-internet-routing-bird-bgp.md) | Operating NixOS edge routers with BIRD2 BGP |
| [NixOS router BIRD module internals](05c-nixos-router-bird-module-internals.md) | How the NixOS BIRD module generates config and reloads safely |
| [TLS front door](06-tls-front-door.md) | Automated ACME certificates, Caddy/Nginx reverse proxies, and mTLS |
| [Data services](07-data-service.md) | Stateful PostgreSQL/Redis operation, backups, and `stateVersion` safety |
| [NixOS containers](08-nixos-containers.md) | Lightweight declarative `systemd-nspawn` containers |
| [Podman and Docker](09-podman-docker.md) | Rootless OCI containers and declarative `virtualisation.oci-containers` |
| [Observability](10-observability.md) | Prometheus exporters, Loki/journald shipping, and Grafana dashboards |
| [k3s (optional)](11-k3s-optional.md) | Single-node and small-cluster Kubernetes on NixOS |
| [NixOS VEX](12-nixos-vex.md) | Vulnerability Exploitability eXchange (VEX) triage for NixOS closures |
| [Vulnerability inventory across profiles](13-vuln-inventory-across-profiles.md) | Scanning SBOMs and CVEs across NixOS system and user profiles |
| [Continuous compliance as code](14-continuous-compliance-as-code.md) | Turning SOC 2, HIPAA, and GDPR controls into NixOS assertions, VM tests, and runtime evidence |

## Choosing a secrets strategy

Every NixOS deployment must choose how credentials reach running services without touching `/nix/store`:

1. **Static encrypted secrets in Git (`sops-nix` or `agenix`)**: Best for small-to-medium fleets where API keys, TLS private keys, and database passwords live alongside host configs in Git, encrypted to each host's SSH or `age` public key and decrypted to `/run/secrets` at boot.
2. **Dynamic runtime secrets (`Vault` / `OpenBao`)**: Best for larger or compliance-heavy fleets requiring automatic lease rotation, dynamic database credentials, and centralized audit logs.
3. **TPM2-sealed host credentials (`systemd-creds`)**: Useful for binding host-local secrets (such as disk unlock keys or machine-specific tokens) to measured boot state via TPM2.

## Defense-in-depth architecture

A production NixOS service stack layers four independent controls so a single compromise does not yield full host access:

- **Credential isolation**: Secrets live in `tmpfs` (`/run/secrets` or `/run/credentials/<unit>`) with `0400` ownership scoped to the service user, never in world-readable `/nix/store` or `Environment=` strings.
- **Process confinement**: Every service unit drops root privileges (`DynamicUser=true` or dedicated system user), restricts filesystem visibility (`ProtectSystem=strict`, `ProtectHome=true`), and blocks privilege escalation (`NoNewPrivileges=true`, `SystemCallFilter=@system-service`).
- **Network perimeter**: `networking.nftables.enable = true` enforces default-deny ingress, binds internal services to loopback or WireGuard interfaces, and terminates public TLS at a hardened reverse proxy.
- **Closure visibility**: SBOMs and VEX documents generated from `system.build.toplevel` let operators audit which CVEs actually exist in deployed closures before patching.
