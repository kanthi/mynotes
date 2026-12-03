---
title: Capstone and recovery
---

# Capstone and recovery

This part brings together declarative host provisioning, reproducibility verification, hardening, multi-node deployment, and disaster recovery into an end-to-end operational build. Rather than treating installation, security, and recovery as separate exercises, each chapter builds on the same flake repository and proves that a host can be rebuilt from scratch, rolled back under failure, and restored from backup without manual state.

## Chapters in this part

| Chapter | Role | Focus |
| :--- | :--- | :--- |
| [Scope and plan](01-scope-and-plan.md) | Architecture | Defining host roles, threat boundaries, storage layout, and acceptance criteria |
| [Implement](02-implement.md) | Provisioning | Writing the flake, modules, and service definitions for the target system |
| [Harden and document](03-harden-and-document.md) | Security | Applying systemd sandboxing, firewalling, secret isolation, and runbooks |
| [Prove rebuild](04-prove-rebuild.md) | Verification | Destroying and reprovisioning from Git + backups to prove zero hidden state |
| [Optional multi-node](05-optional-multi-node.md) | Scaling | Extending the flake to shared modules, remote builders, and fleet rollouts |
| [Disaster recovery](06-disaster-recovery.md) | Continuity | Restoring encrypted volumes, host keys, and stateful services after hardware loss |
| [Rollback and tests](07-rollback-and-tests.md) | Resilience | Exercising generation rollbacks, `nixosTests` VM gates, and failure injection |
| [Retrospective](08-retrospective.md) | Review | Auditing operational gaps, technical debt, and post-incident improvements |

## Prerequisites and execution order

Work through chapters `01` through `04` sequentially before attempting `05` through `07`:

1. **Pin inputs first**: Lock `nixpkgs` and auxiliary inputs (`disko`, `sops-nix` or `agenix`) in `flake.lock` before writing host modules so every test runs against an identical evaluation graph.
2. **Separate state from configuration**: Keep all mutable application data on dedicated subvolumes or datasets excluded from ephemeral root wipes, and verify backup restore paths *before* declaring the build complete.
3. **Automate verification**: Every hardening or recovery claim must be backed by a repeatable command (`nix flake check`, `nixos-rebuild build-vm`, or a timed restore drill) rather than manual inspection.

> [!IMPORTANT]
> A NixOS configuration is only as reproducible as its recovery drill. If a host cannot be wiped, reprovisioned from `flake.nix`, and restored from encrypted backups within your target recovery time objective, undocumented manual state still exists on disk.
