---
title: Architecture review
---

# Architecture review

A NixOS repository that works for one developer laptop often collapses under a fleet of production servers: evaluation times balloon to minutes, every host pulls a different `nixpkgs` revision, secrets leak into `/nix/store`, and `mkForce` overrides silently disable security controls. An architecture review audits five boundaries before scaling a NixOS codebase.

## Flake and input topology

Every duplicate `nixpkgs` input in `flake.lock` forces Nix to evaluate the entire package set and module library an extra time. Inspect `flake.lock` or run `nix flake metadata` to verify that downstream inputs (`home-manager`, `disko`, `sops-nix`, `agenix`, `lanzaboote`) follow your primary `nixpkgs` pin:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    disko = {
      url = "github:nix-community/disko";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    sops-nix = {
      url = "github:Mic92/sops-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };
}
```

Check for these red flags in `flake.nix`:

- **Multiple `nixpkgs` instances without justification**: Verify with `nix flake metadata --json | jq '.locks.nodes | to_entries | map(select(.value.original.repo? == "nixpkgs")) | length'`. Unless you intentionally pin an older `nixpkgs-stable` for a legacy service, the count should be `1`.
- **Impure fetchers**: `builtins.fetchTarball` or `builtins.fetchGit` without a pinned `sha256` / `rev` breaks reproducibility and fails in pure flake evaluation.
- **Global `allowUnfree = true` without scope**: Prefer `nixpkgs.config.allowUnfreePredicate` listing exact allowed package names so proprietary binaries cannot slip into builds unnoticed.

## Module system boundaries

Well-structured NixOS repositories separate **role modules** (what a service does), **host definitions** (hardware, `disko` layout, network interfaces, `stateVersion`), and **reusable library helpers**.

### Avoiding priority wars and circular imports

- **Typed options over ad-hoc `specialArgs`**: Pass host metadata through declared `options` with `lib.mkOption` and explicit `types.*` instead of dumping arbitrary attrsets into `specialArgs`. Typed options catch typos at evaluation time and generate valid documentation.
- **Static `imports` lists**: Never compute `imports` conditionally from `config.*` (for example `imports = lib.optionals config.myRole.web [ ./nginx.nix ];`). That pattern triggers infinite recursion because the module system must resolve all `imports` before computing `config`. Import the module unconditionally and gate its body with `lib.mkIf cfg.enable { ... }`.
- **Reserve `lib.mkForce` for emergencies**: Frequent `mkForce` usage indicates poorly factored base profiles. Use `lib.mkDefault` in base profiles so host-specific modules can override values cleanly without priority escalation.

## Secrets and credential isolation

Everything evaluated into a NixOS configuration—including string literals in `.nix` files, `environment.etc.*.text`, and `systemd.services.*.environment`—is written into `/nix/store` with world-readable `0444` permissions.

> [!CAUTION]
> Any secret placed directly in a Nix expression, `flake.nix`, or systemd `Environment=` attribute is readable by every local user and any process with read access to `/nix/store`, and persists in store backups until garbage-collected.

Audit every host configuration against these rules:

1. **Runtime decryption**: Secrets are encrypted in Git (via `sops-nix` or `agenix`) and decrypted at activation into `tmpfs` (`/run/secrets/`) with `0400` permissions owned by the service user.
2. **Systemd credentials**: Services running under `DynamicUser = true` consume secrets via `systemd.services.<name>.serviceConfig.LoadCredential = "db_pass:/run/secrets/db_pass";`, reading from `$CREDENTIALS_DIRECTORY/db_pass` rather than relaxing file permissions on `/run/secrets`.
3. **Host identity separation**: Each host decrypts only its own secrets using its SSH host key (`age`) or TPM2-sealed key, never a shared fleet-wide decryption key.

## Build, cache, and CI verification

A production NixOS repository should never rely on individual workstations to build and push closures ad hoc.

| Control | Healthy Production State | Anti-Pattern |
| :--- | :--- | :--- |
| **Binary cache** | Signed private cache (Harmonia, Attic, or S3) populated by CI | Developers pushing unsigned closures or building on prod hosts |
| **Remote builders** | Dedicated builder with restricted SSH (`nix-daemon --stdio`) | Root SSH access granted to CI runners across prod hosts |
| **CI gates** | `nix flake check` + `nixosTests` run on every PR | Merging changes after only `nix eval` or local syntax checks |
| **Deployment** | Git-SHA-tagged closure deployed via `deploy-rs` or `nixos-rebuild` | Manual `ssh` + `nixos-rebuild switch` from dirty local trees |

Verify that CI tests the exact `toplevel` derivations that will be deployed:

```bash
nix flake check --all-systems --no-build
nix build .#checks.x86_64-linux.integration-smoke -L
```

## Architecture review checklist

Before signing off on a NixOS platform design, confirm every item below:

- [ ] `flake.lock` contains no unintended duplicate `nixpkgs` or `flake-utils` nodes.
- [ ] Every host declares `system.stateVersion` explicitly and pins it to initial provisioning.
- [ ] No plaintext tokens, private keys, or passwords appear in `nix eval` outputs or `/nix/store`.
- [ ] Custom overlays are scoped, documented, and covered by `checks.<system>.*` builds.
- [ ] Hardware/storage (`disko`, `hardware-configuration.nix`) is decoupled from service roles so services can be tested inside `nixosTests` VMs.
- [ ] Binary cache signing keys are rotated and stored outside the Nix store, and `nix.settings.trusted-users` is restricted to `root` and the deployment/CI automation account.
