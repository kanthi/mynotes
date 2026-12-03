---
title: 'deploy-rs 1.0 in 2026: Tagged Pins, Groups, and Multi-Profile App Deploys'
---

# deploy-rs 1.0 in 2026: Tagged Pins, Groups, and Multi-Profile App Deploys

Rebooting or running `nixos-rebuild` on an entire host just to roll out a new Go API binary couples OS maintenance to application CI/CD. A kernel or OpenSSL bump should not block a hotfix to your web service, and an application deploy should not require `root` privileges.

`deploy-rs` 1.0+ decouples these lifecycles by treating a NixOS host as a container for **multiple independent Nix profiles**—one `system` profile owned by `root`, and any number of unprivileged application profiles (`api`, `worker`, `frontend`) owned by dedicated service users, rolled out by tags or groups, and guarded by four layers of rollback defense.

![Four layers of deploy-rs rollback defense: autoRollback on activation error, systemd service status check, application HTTP health probe catching HTTP 500, and magicRollback watchdog catching SSH or firewall lockouts](../../images/diagram-nix-deploy-rs-rollback-layers.svg)

## Multi-profile host architecture

Each entry under `deploy.nodes.<host>.profiles` manages its own symlink under `/nix/var/nix/profiles/`, its own activation script, and its own `user` privilege context:

```nix
{
  deploy.nodes.app-01 = {
    hostname = "app-01.internal.example.net";
    sshUser = "deploy";
    magicRollback = true;
    autoRollback = true;
    confirmTimeout = 45;

    profiles = {
      # Layer 1: OS and kernel, owned by root
      system = {
        user = "root";
        path = deploy-rs.lib.x86_64-linux.activate.nixos self.nixosConfigurations.app-01;
      };

      # Layer 2: Unprivileged API service profile
      api = {
        user = "app-api";
        profilePath = "/nix/var/nix/profiles/per-user/app-api/api";
        path = deploy-rs.lib.x86_64-linux.activate.custom
          self.packages.x86_64-linux.my-api
          ''
            set -euo pipefail
            systemctl --user restart my-api.service
            # Wait for systemd unit to settle, then probe HTTP health
            for i in $(seq 1 15); do
              if curl -fsS http://127.0.0.1:8080/healthz >/dev/null; then
                exit 0
              fi
              sleep 1
            done
            echo "Health check failed after 15s" >&2
            exit 1
          '';
      };
    };
  };
}
```

Two NixOS prerequisites make unprivileged `systemd --user` profiles work reliably across reboots:

1. **Enable lingering** on the service user (`users.users.app-api.linger = true;`) so `systemd --user` stays alive when no SSH session is open.
2. **Pre-create the per-user profile directory** via `systemd.tmpfiles.rules` (`"d /nix/var/nix/profiles/per-user/app-api 0755 app-api app-api -"`) so `deploy-rs` can update the profile symlink without `root` escalation.

> [!TIP]
> Reference `profilePath` from your `systemd --user` unit's `ExecStart` (e.g. `/nix/var/nix/profiles/per-user/app-api/api/bin/my-api`) rather than a hardcoded `/nix/store/...` path. When `deploy-rs` swaps the profile symlink and restarts the unit, `systemd` automatically picks up the new binary—and if `autoRollback` reverts the symlink and restarts the unit, it cleanly reverts to the previous binary.

## Four-layer rollback defense

A production deployment can fail in four distinct ways. Each layer in `deploy-rs` catches a failure mode the others miss:

| Layer | Mechanism | Failure Mode Caught |
| :--- | :--- | :--- |
| **1. `autoRollback`** | Non-zero exit code from activation script triggers immediate revert | Syntax errors, missing env vars, broken `switch-to-configuration` |
| **2. Service status check** | `systemctl is-active` / `ExecStartPost` inside activation | Binary crashes immediately on startup (segfault, bad config flag) |
| **3. Application health probe** | `curl -fsS http://127.0.0.1:8080/healthz` loop in `activate.custom` | Process starts and binds port, but returns HTTP `500` or fails DB connect |
| **4. `magicRollback` watchdog** | Remote timer reverts if local `deploy` fails to delete canary over SSH | `nftables` lockout, broken `sshd`, routing table blackhole |

If layer 3 fails (the `curl` loop exits `1`), `autoRollback` immediately restores the previous `/nix/var/nix/profiles/per-user/app-api/api` symlink and re-runs the previous profile's activation script—restarting `my-api.service` back onto the known-good release in under two seconds.

## Tagged pins and staged group rollouts

In 2025-2026 production pipelines, pin `deploy-rs` in `flake.lock` to a tagged release (`github:serokell/deploy-rs/v1.0.0` or commit-pinned input) rather than tracking a moving default branch. Combine that with node/profile targeting to run canary-first deployments from CI:

```bash
# Stage 1: Deploy only the `api` profile to the canary node
nix run .#deploy-rs -- --skip-checks .#canary-01.api

# Stage 2: Verify canary metrics/logs, then roll out `api` to production nodes
for host in app-01 app-02 app-03; do
  nix run .#deploy-rs -- --skip-checks ".#${host}.api"
done
```

For large fleets where you want native tag selection (`@canary`, `@web`) and parallel evaluation out of the box without writing shell loops, pair `deploy-rs` with [Colmena](04-colmena.md) or drive `deploy` from a structured CI matrix generated by `nix eval --json .#deploy.nodes`.

## Failure modes and guardrails

| Failure Mode | Root Cause | Prevention |
| :--- | :--- | :--- |
| `Permission denied` updating `per-user` profile | `/nix/var/nix/profiles/per-user/<user>` not created or wrong owner | Manage the directory with `systemd.tmpfiles.rules` owned by `<user>`. |
| `systemctl --user` fails with `Failed to connect to bus` | `XDG_RUNTIME_DIR` not set in non-login `sudo` shell | Export `XDG_RUNTIME_DIR="/run/user/$(id -u)"` inside the `activate.custom` script and enable `linger = true`. |
| `autoRollback` leaves broken app running | Activation script checks `exit 0` before app finishes booting | Always block in `activate.custom` until the `/healthz` HTTP probe succeeds or times out. |
| `activate.custom` fails on rollback too | Rollback runs the *old* activation script; if external DB state changed, old script may fail | Keep activation scripts idempotent and avoid destructive one-way state mutations inside activation. |
