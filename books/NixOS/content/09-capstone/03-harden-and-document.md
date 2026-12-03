---
title: 'Capstone: harden and document'
---

# Capstone: harden and document

Manual `nixos-rebuild` invocations over interactive SSH do not scale and lack automatic rollback if a network or firewall change locks out the operator. Hardening the deployment path with `deploy-rs`, enforcing `nixpkgs` build verification in CI, and backing closures with a signed binary cache turns a working host into an auditable delivery pipeline.

## Remote deployment with deploy-rs

`deploy-rs` builds the target system closure on the operator workstation (or a designated remote builder), copies only the delta to the target over SSH, activates the new profile, and waits for a confirmation heartbeat. If the operator loses SSH connectivity after activation—for example due to a broken `nftables` rule—`deploy-rs` automatically reverts to the previous generation within its confirmation timeout (`confirmTimeout`).

Add a `deploy` output to `flake.nix`:

```nix
# flake.nix (deploy output excerpt)
deploy.nodes.nix-target-01 = {
  hostname = "10.77.0.20";
  sshUser = "ops";
  user = "root";
  fastConnection = true;
  autoRollback = true;
  magicRollback = true;
  confirmTimeout = 30;
  activationTimeout = 120;

  profiles.system = {
    path = deploy-rs.lib.x86_64-linux.activate.nixos
      self.nixosConfigurations.nix-target-01;
  };
};
```

> [!IMPORTANT]
> Keep `magicRollback = true` and `autoRollback = true` enabled for all production and lab targets. Never disable `magicRollback` to work around a slow activation; instead, increase `activationTimeout` or move heavy one-time migrations out of `system.activationScripts`.

Include `deploy-rs`'s built-in schema validation in `checks.${system}` so `nix flake check` catches malformed node definitions before deployment:

```nix
# flake.nix (checks excerpt)
checks.${system} =
  (deploy-rs.lib.${system}.deployChecks self.deploy)
  // {
    eval-target = self.nixosConfigurations.nix-target-01.config.system.build.toplevel;
  };
```

Execute a remote deployment and capture the activation log:

```bash
nix run nixpkgs#deploy-rs -- .#nix-target-01 \
  2>&1 | tee ~/lab/nixos/capstone/harden/deploy-01.log
```

## Signing and serving a binary cache

Compiling packages on target nodes wastes disk I/O and CPU on production hosts. In the lab topology, `nix-dev` (`10.77.0.10`) builds closures and serves signed NARs via Harmonia on port `5000`. Target hosts pull pre-built store paths without needing compilers or build-time secrets.

Generate a signing keypair on the builder (`nix-dev`) and configure Harmonia:

```bash
# On nix-dev (10.77.0.10)
sudo nix-store --generate-binary-cache-key nix-dev-cache-1 \
  /var/lib/harmonia/cache-priv-key.pem \
  /var/lib/harmonia/cache-pub-key.pem
```

```nix
# Builder configuration on nix-dev
services.harmonia = {
  enable = true;
  signKeyPaths = [ "/var/lib/harmonia/cache-priv-key.pem" ];
  settings.bind = "0.0.0.0:5000";
};
networking.firewall.allowedTCPPorts = [ 5000 ];
```

Configure `nix-target-01` to trust the builder's public key and prefer the local cache over upstream `cache.nixos.org` when paths are already built:

```nix
# modules/nixos/base.nix
{ ... }:
{
  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    substituters = [
      "http://10.77.0.10:5000?priority=10"
      "https://cache.nixos.org?priority=40"
    ];
    trusted-public-keys = [
      "nix-dev-cache-1:EXAMPLE_BASE64_PUBLIC_KEY_HERE="
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
    ];
    trusted-users = [ "root" "ops" ];
  };
}
```

Document trust boundaries in `docs/TRUST.md`: list every entry in `trusted-public-keys` and `trusted-users`, and note why `ops` is granted `trusted-users` (required for `deploy-rs` / `nix copy` store path registration) and what privilege escalation surface that entails (any user in `trusted-users` can load unsigned store paths or local substituters).

## Continuous integration checks

CI must evaluate the exact locked `flake.lock` on every push and pull request, running `nix flake check` and building the target `toplevel` closure. When using GitHub Actions (or a self-hosted runner on `nix-dev`), pin action versions and push built closures to the binary cache so operators pull cached artifacts immediately after merge.

```yaml
# .github/workflows/ci.yml
name: NixOS Capstone CI
on:
  push:
    branches: [main, capstone-a]
  pull_request:

jobs:
  check-and-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: DeterminateSystems/nix-installer-action@main
      - uses: DeterminateSystems/magic-nix-cache-action@main
      - name: Check flake formatting and evaluations
        run: nix flake check --print-build-logs
      - name: Build target system toplevel
        run: |
          nix build .#nixosConfigurations.nix-target-01.config.system.build.toplevel \
            --no-link --print-build-logs
```

> [!TIP]
> If your CI runner lacks KVM (`/dev/kvm`), `nixosTest` VM checks cannot execute there. Split CI into two jobs: `eval-and-build` on standard runners (`nix flake show` + `toplevel` build) and `vm-tests` on a self-hosted runner with nested virtualization enabled (`nix-dev`).

## Hardening the target host

Apply baseline systemd and SSH hardening before declaring the host production-ready. Disable root SSH login, disable password authentication, and restrict `sshd` to Ed25519 keys:

```nix
# modules/nixos/ssh-hardening.nix
{ ... }:
{
  services.openssh = {
    enable = true;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
      X11Forwarding = false;
      AllowUsers = [ "ops" ];
    };
  };

  services.fail2ban.enable = true;
}
```

Verify the hardened SSH posture and service sandboxing scores on `nix-target-01`:

```bash
ssh ops@10.77.0.20 "systemd-analyze security capstone-app.service | tail -n 5"
```

## Updating DEPLOY.md and TRUST.md

Record the operational contract in `docs/DEPLOY.md` so any engineer can deploy without guessing flags:

1. Exact `deploy-rs` command and target profile (`nix run nixpkgs#deploy-rs -- .#nix-target-01`).
2. Confirmation timeout (`30s`) and how `magicRollback` behaves if SSH drops.
3. Cache warmup check (`nix path-info --store http://10.77.0.10:5000 ...`) before deploying over slow links.

## Deployment and cache failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `deploy-rs` fails with `cannot add path '...' because it lacks a signature` | `ops` is missing from `nix.settings.trusted-users` on target | Add `"ops"` to `trusted-users` and bootstrap once as `root` |
| `magicRollback` triggers even though host is healthy | `confirmTimeout` expired before activation finished or DNS/routing flap | Check `journalctl -u deploy-rs-canary` on target; increase `activationTimeout` |
| Target ignores Harmonia cache and compiles locally | Missing `?priority=10` or mismatched `trusted-public-keys` | Verify key name prefix matches `nix-store --generate-binary-cache-key` output |
| CI fails on `nix flake check` with `KVM is not available` | GitHub-hosted runner lacks `/dev/kvm` for `nixosTest` | Route VM checks to a KVM-enabled self-hosted runner or guard in CI matrix |

With automated deployment, CI, and binary caching verified, proceed to [Prove rebuildability](04-prove-rebuild.md) to write behavioral `nixosTest` suites and complete the operational runbook.
