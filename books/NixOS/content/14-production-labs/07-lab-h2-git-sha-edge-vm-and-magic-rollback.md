---
title: 'Lab H2: Git-SHA Edge VM, Systemd Sandboxing, and Magic Rollback'
---

# Lab H2: Git-SHA Edge VM, Systemd Sandboxing, and Magic Rollback

Deploying an edge reverse proxy or API gateway to a remote VM without automated rollback turns a bad firewall rule or broken `systemd` unit into a manual console recovery incident. Combining Git-SHA build stamping, strict `systemd` service sandboxing, and `deploy-rs` Magic Rollback ensures every running host maps to an exact Git commit and recovers automatically if a deployment severs management access.

## Stamping Every Build with the Git Commit SHA

NixOS exposes `system.configurationRevision` to record the exact Git revision that produced a generation. When `self.rev` is available (a clean Git working tree), it populates `/etc/os-release` (`BUILD_ID`), `nixos-version --json`, and custom metadata endpoints.

```nix
# modules/build-identity.nix
{ self, lib, ... }:

let
  gitRev = self.rev or (if self ? dirtyRev then self.dirtyRev else "dirty-unknown");
in
{
  system.configurationRevision = gitRev;

  # Expose an immutable JSON stamp for health probes and Prometheus textfile collectors
  environment.etc."build-identity.json".text = builtins.toJSON {
    revision = gitRev;
    shortRev = self.shortRev or "dirty";
    lastModifiedDate = self.lastModifiedDate or "unknown";
  };
}
```

Verify the active revision on any deployed host:

```bash
nixos-version --json | jq -r '.configurationRevision'
cat /etc/build-identity.json
```

> [!WARNING]
> Flakes refuse to set `self.rev` when the Git repository has uncommitted or untracked changes, falling back to `dirtyRev`. Enforce `self ? rev` in CI release builds so dirty working trees can never be deployed to edge nodes.

## Hardening the Edge Service with Systemd Sandboxing

Edge-facing services (reverse proxies, webhook receivers, or API gateways) sit at the network perimeter and must run with minimal kernel surface area. Instead of running as `root` with full filesystem visibility, bind the service to an ephemeral `DynamicUser`, drop all capabilities, and lock down syscalls and address families. Refer to [Systemd Services via Nix](../03-nixos-host/07-systemd-via-nix.md) for the underlying unit mechanics.

```nix
# modules/edge-api.nix
{ pkgs, ... }:

let
  edgeServer = pkgs.writeShellApplication {
    name = "edge-health-api";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec python3 -m http.server 8080 --bind 0.0.0.0 --directory /etc
    '';
  };
in
{
  systemd.services.edge-api = {
    description = "Sandboxed Edge API Service";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];

    serviceConfig = {
      ExecStart = "${edgeServer}/bin/edge-health-api";
      DynamicUser = true;
      Restart = "on-failure";
      RestartSec = "2s";

      # Filesystem isolation
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectKernelTunables = true;
      ProtectKernelModules = true;
      ProtectKernelLogs = true;
      ProtectControlGroups = true;
      ReadOnlyPaths = [ "/etc/build-identity.json" ];

      # Privilege and syscall restrictions
      NoNewPrivileges = true;
      CapabilityBoundingSet = "";
      AmbientCapabilities = "";
      RestrictSUIDSGID = true;
      LockPersonality = true;
      MemoryDenyWriteExecute = true; # Disable if using JIT runtimes (V8/JVM/LuaJIT)
      RestrictRealtime = true;
      RestrictNamespaces = true;

      # Network and syscall filtering
      RestrictAddressFamilies = [ "AF_INET" "AF_INET6" ];
      SystemCallArchitectures = "native";
      SystemCallFilter = [
        "@system-service"
        "~@privileged"
        "~@resources"
        "~@obsolete"
      ];

      # Resource caps
      MemoryMax = "256M";
      CPUQuota = "50%";
      TasksMax = 64;
    };
  };

  networking.firewall.allowedTCPPorts = [ 22 8080 ];
}
```

Measure the resulting exposure score on the live VM:

```bash
systemd-analyze security edge-api.service
# Target: Overall exposure level <= 1.5 SAFE
```

## `deploy-rs` and Magic Rollback

`nixos-rebuild switch --target-host` runs `switch-to-configuration` over SSH and exits. If the new generation breaks `sshd`, misconfigures `nftables`, or drops the primary NIC, the host remains unreachable until someone attaches a serial console.

`deploy-rs` solves this with a two-phase **Magic Rollback** protocol:

```text
Deployer (CI/Laptop)                         Target Edge VM
        │                                          │
        ├── 1. nix copy closure ──────────────────▶│
        ├── 2. Start rollback watchdog (timer) ───▶│ (confirmTimeout = 30s)
        ├── 3. Activate new profile ──────────────▶│
        │                                          │
        │      [Case A: SSH survives]              │
        ├── 4. Write lock/confirm file ───────────▶│ Watchdog cancels; deploy succeeds
        │                                          │
        │      [Case B: Firewall/SSH breaks]       │
        │   ✕  Confirmation fails / times out      │ Watchdog triggers automatic
        │                                          │ switch back to previous profile
```

Configure `deploy-rs` in `flake.nix` for the edge VM:

```nix
# flake.nix (deploy-rs excerpt)
{
  outputs = { self, nixpkgs, deploy-rs, ... }:
    let
      system = "x86_64-linux";
    in
    {
      nixosConfigurations.edge-vm-01 = nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit self; };
        modules = [
          ./modules/build-identity.nix
          ./modules/edge-api.nix
          ./hosts/edge-vm-01
        ];
      };

      deploy.nodes.edge-vm-01 = {
        hostname = "192.168.100.50";
        sshUser = "deploy";
        fastConnection = true;

        # Timeout (seconds) before Magic Rollback reverts the generation
        confirmTimeout = 30;
        magicRollback = true;
        autoRollback = true;

        profiles.system = {
          user = "root";
          path = deploy-rs.lib.${system}.activate.nixos self.nixosConfigurations.edge-vm-01;
        };
      };

      checks.${system} = deploy-rs.lib.${system}.deployChecks self.deploy;
    };
}
```

## Testing Magic Rollback Against a Deliberate Lockout

Before trusting Magic Rollback in production, test it against a local QEMU VM (`nixos-rebuild build-vm`) or staging VM by introducing a breaking firewall change:

1. **Deploy the healthy baseline**:

   ```bash
   nix run github:serokell/deploy-rs -- .#edge-vm-01
   curl -fsSL http://192.168.100.50:8080/build-identity.json
   ```

2. **Introduce a breaking change** (for example, `networking.firewall.allowedTCPPorts = lib.mkForce [ 8080 ];`, which omits port `22`), commit it, and deploy:

   ```bash
   nix run github:serokell/deploy-rs -- .#edge-vm-01
   ```

3. **Observe the recovery**:
   - `deploy-rs` activates the new profile, cutting off its own SSH confirmation channel.
   - After `confirmTimeout = 30` seconds without receiving the confirmation token, the on-host watchdog runs the previous generation's `activate` script, restoring port `22`.
   - `deploy-rs` reports activation failure and exits non-zero, while `ssh deploy@192.168.100.50` works again immediately.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **`MemoryDenyWriteExecute` kills service** | Node.js, Python extensions using `ctypes`, or JVM/LuaJIT require `PROT_EXEC` writable pages. | Omit `MemoryDenyWriteExecute = true` for JIT runtimes while keeping `NoNewPrivileges` and `SystemCallFilter`. |
| **False-positive Magic Rollback** | `confirmTimeout = 30` expires while a slow `ExecStartPre` or database migration blocks `switch-to-configuration`. | Keep `ExecStart` non-blocking or raise `confirmTimeout` (e.g., `60`–`120`s) for hosts with slow activation hooks. |
| **`autoRollback` vs `magicRollback` confusion** | `autoRollback` only reverts if `activate` exits non-zero; it cannot catch network/SSH lockouts where `activate` exits `0`. | Keep both `autoRollback = true` and `magicRollback = true` enabled on all remote nodes. |
| **`deployChecks` fails on wrong arch** | Running `deploy-rs` from an `aarch64-darwin` laptop evaluates `activate.nixos` for `x86_64-linux`. | Use `deploy-rs.lib.${system}.activate.nixos` matching the target's system and build via a remote Linux builder. |
