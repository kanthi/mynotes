---
title: Rollback and tests
---

# Rollback and tests

A declarative host is only half-verified if it builds forward cleanly. Production confidence requires proving that a broken configuration—one that drops SSH, crashes a critical systemd unit, or corrupts a reverse proxy—can be reverted deterministically and that the automated test suite catches regressions before deployment.

## How NixOS generation rollback works

Every `nixos-rebuild switch` or `nixos-rebuild boot` creates a new numbered symlink in `/nix/var/nix/profiles/system-N-link` pointing to a `nixos-system-<host>-<version>` derivation in `/nix/store`. Activation runs `$out/bin/switch-to-configuration switch`, which:

1. Updates `/run/current-system` to the new store path.
2. Rewrites `/etc` symlinks atomically via `systemd-tmpfiles` and activation scripts.
3. Reloads or restarts changed systemd units based on unit file hashes and `X-Restart-Triggers`.
4. Installs a bootloader entry (systemd-boot or GRUB) for every retained generation.

Rolling back reverses steps 1–3 using the previous profile link without rebuilding anything:

```bash
# List available system generations
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system

# Roll back immediately to the previous generation
sudo nixos-rebuild switch --rollback

# Or activate a specific generation number directly
sudo /nix/var/nix/profiles/system-42-link/bin/switch-to-configuration switch
```

> [!IMPORTANT]
> If a bad generation breaks user-space networking or SSH, `switch --rollback` cannot be invoked remotely. Boot-time rollback via the systemd-boot or GRUB menu remains available as long as `/boot` holds the target generation's kernel and initrd.

## Remote rollback with deploy-rs

When deploying over SSH to a remote host, a firewall typo or broken `systemd-networkd` unit severs the connection before you can run `--rollback`. Tools like `deploy-rs` solve this with **magic rollback**:

1. The deployer activates the new profile and starts a temporary watchdog on the target host.
2. Once activation succeeds, the deployer must write a confirmation token over a fresh SSH connection within `confirmTimeout` (default 30 seconds).
3. If the confirmation never arrives—because SSH died or health checks failed—the target host automatically executes `switch-to-configuration switch` back to the previous generation.

A production `deploy-rs` configuration in `flake.nix` looks like this:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    deploy-rs = {
      url = "github:serokell/deploy-rs";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, deploy-rs, ... }: {
    deploy.nodes.edge-01 = {
      hostname = "edge-01.internal";
      sshUser = "deploy";
      user = "root";
      interactiveSudo = false;
      remoteBuild = false;
      magicRollback = true;
      autoRollback = true;
      confirmTimeout = 30;
      activationTimeout = 240;

      profiles.system = {
        path = deploy-rs.lib.x86_64-linux.activate.nixos
          self.nixosConfigurations.edge-01;
      };
    };

    checks = builtins.mapAttrs
      (system: deployLib: deployLib.deployChecks self.deploy)
      deploy-rs.lib;
  };
}
```

> [!WARNING]
> `magicRollback` only protects against **activation-phase** failures and network lockouts. If a bad kernel parameter or initrd change causes a panic during the next reboot, `magicRollback` has already confirmed and exited; you must rely on out-of-band console access or bootloader fallback.

## Controlled fault-injection drills

Do not wait for an outage to discover how your host behaves under rollback. Run three fault-injection drills on a staging or capstone guest and record the exact timings and commands in `docs/playbooks/PL-rollback.md`.

### Drill 1: Broken systemd service

Introduce a failing `ExecStart` in your application module (for example, pointing to `/bin/false` or an invalid flag) and deploy:

```bash
# Deploy the intentionally broken revision
nix run github:serokell/deploy-rs -- .#edge-01
```

Observe the failure mode:

- If the unit has `Restart=always`, `switch-to-configuration` may report success because systemd started the unit before it crashed.
- `deploy-rs` catches this only if the activation script fails (`systemd` unit fails synchronously when `Type=oneshot` or `ExecStartPre` fails) or if a post-deploy check probes the service endpoint.
- Roll back and verify the service returns to `active (running)`:

```bash
ssh deploy@edge-01.internal "sudo nixos-rebuild switch --rollback"
ssh deploy@edge-01.internal "systemctl is-active my-app.service"
```

### Drill 2: Reverse-proxy syntax or upstream failure

Test a broken Nginx or Caddy virtual host. In NixOS, `services.nginx.enable` validates configuration at build time via `nginx -t` inside the derivation check phase, catching syntax errors before deployment. Runtime errors—such as pointing `proxyPass` at a closed port or misconfiguring an ACME challenge—pass build-time checks and return `502 Bad Gateway`.

Verify that rolling back restores `200 OK`:

```bash
curl -fsS -o /dev/null -w "%{http_code}\n" https://app.example.internal/healthz
```

### Drill 3: Firewall SSH lockout

Temporarily remove port `22` from `networking.firewall.allowedTCPPorts` and deploy with `magicRollback = true`:

```bash
nix run github:serokell/deploy-rs -- .#edge-01
```

Watch the terminal output: `deploy-rs` activates the firewall, loses its confirmation SSH attempt, waits `confirmTimeout` seconds, and the target-side watchdog restores the previous `nftables` ruleset. Confirm SSH connectivity returns without manual console intervention.

## Stateful vs stateless rollback boundaries

NixOS rolls back `/nix/store`, `/etc`, and systemd unit definitions atomically, but it **never** rolls back persistent mutable state in `/var/lib`, `/srv`, or `/home`.

| Layer | Rolled back automatically? | Risk during rollback | Mitigation |
| :--- | :--- | :--- | :--- |
| `/nix/store` binaries & libs | Yes | None (immutable) | Keep `gc` retention >= 7 days |
| `/etc` & systemd units | Yes | Symlink race if manual edits exist | Avoid manual edits in `/etc` |
| PostgreSQL / SQLite data | No | Down-migration incompatibility | Forward-compatible schemas + `pgBackRest` / `restic` snapshot before deploy |
| `sops-nix` / `agenix` secrets | Partially (ciphertext in store) | Key rotation mismatch if old host key removed | Keep previous decryption key during transition window |
| `/boot` EFI partition | Limited by `configurationLimit` | Old kernel pruned if `/boot` is small | Set `boot.loader.systemd-boot.configurationLimit = 10` |

> [!CAUTION]
> Never run `nix-collect-garbage -d` immediately after a deployment. If a regression surfaces two hours later, deleting old generations removes your local rollback target and forces a full rebuild from git history.

## Verification test suite

A green `nix flake check` should validate evaluation, formatting, custom library functions, and end-to-end VM behavior using `nixosTest`. Below is a complete `checks.x86_64-linux` integration test that boots the capstone host configuration in a headless QEMU VM, verifies secret decryption, checks the reverse proxy, and tests generation rollback inside the VM:

```nix
{ pkgs, self, ... }:
pkgs.testers.runNixOSTest {
  name = "capstone-rollback-and-health";

  nodes.server = { config, pkgs, ... }: {
    imports = [ self.nixosModules.capstoneApp ];

    services.capstoneApp = {
      enable = true;
      port = 8080;
    };

    services.caddy = {
      enable = true;
      virtualHosts."http://localhost".extraConfig = ''
        reverse_proxy 127.0.0.1:8080
      '';
    };

    specialisation.broken.configuration = {
      services.capstoneApp.port = pkgs.lib.mkForce 9999;
    };
  };

  testScript = ''
    server.start()
    server.wait_for_unit("capstone-app.service")
    server.wait_for_unit("caddy.service")
    server.wait_for_open_port(80)

    # Verify healthy baseline
    out = server.succeed("curl -fsS http://localhost/healthz")
    assert "ok" in out, f"unexpected healthz response: {out}"

    # Switch to broken specialisation (proxy points to 8080, app on 9999)
    server.succeed("/run/current-system/specialisation/broken/bin/switch-to-configuration switch")
    server.wait_for_unit("capstone-app.service")

    # Confirm failure is observable
    status = server.succeed("curl -s -o /dev/null -w '%{http_code}' http://localhost/healthz")
    assert status == "502", f"expected 502 from broken proxy, got {status}"

    # Roll back to base generation and re-verify
    server.succeed("/nix/var/nix/profiles/system/bin/switch-to-configuration switch")
    server.wait_for_open_port(8080)
    out = server.succeed("curl -fsS http://localhost/healthz")
    assert "ok" in out, f"rollback failed to restore healthz: {out}"
  '';
}
```

Run the full check suite locally and verify zero warnings or skipped assertions:

```bash
nix flake check --print-build-logs
```

## Rollback log and failure modes

Document each drill in `docs/playbooks/PL-rollback.md` with the git commit tested, the injected fault, the observed detection signal, the rollback command or automatic trigger, and total recovery time.

| Failure mode | Root cause | Resolution |
| :--- | :--- | :--- |
| `deploy-rs` rolls back a healthy deploy | `confirmTimeout` too short for slow unit startup | Increase `confirmTimeout` or decouple slow warmups with `Type=notify` |
| Rollback leaves stale socket or PID file | Service lacks `RuntimeDirectory=` in systemd unit | Use systemd-managed `RuntimeDirectory=` so state clears on stop |
| `/boot` runs out of space during rebuild | Too many kernels retained on small ESP | Lower `configurationLimit` and run `boot` garbage collection |
| `nixosTest` hangs on `wait_for_unit` | Missing `network-online.target` or DNS timeout in isolated VM | Use `localhost` or static `/etc/hosts` in test nodes; avoid external DNS |

With rollback drills and VM tests passing, proceed to [Retrospective](08-retrospective.md) to audit the project and establish steady-state maintenance.
