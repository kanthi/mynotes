---
title: Host hardening patterns
---

# Host hardening patterns

NixOS eliminates an entire class of configuration drift by making `/nix/store` and `/etc` declarative, but immutability alone does not harden a running host. Production hosts still require kernel parameter tuning, strict privilege boundaries around the Nix daemon, SSH lockdown, and systemd service sandboxing so that compromising one daemon does not yield root access.

## Kernel and `sysctl` Hardening

Restrict kernel pointer exposure, unprivileged eBPF, ptrace attachment, and unsafe filesystem link behavior via `boot.kernel.sysctl` and `boot.blacklistedKernelModules`:

```nix
{ ... }:
{
  boot.kernel.sysctl = {
    # Hide kernel pointers and dmesg from unprivileged users
    "kernel.kptr_restrict" = 2;
    "kernel.dmesg_restrict" = 1;

    # Disable unprivileged eBPF and restrict ptrace to direct children
    "kernel.unprivileged_bpf_disabled" = 1;
    "net.core.bpf_jit_harden" = 2;
    "kernel.yama.ptrace_scope" = 1;

    # Prevent SUID core dumps and symlink/hardlink TOCTOU races
    "fs.suid_dumpable" = 0;
    "fs.protected_hardlinks" = 1;
    "fs.protected_symlinks" = 1;
    "fs.protected_fifos" = 2;
    "fs.protected_regular" = 2;

    # Network stack hardening
    "net.ipv4.conf.all.rp_filter" = 1;
    "net.ipv4.conf.default.rp_filter" = 1;
    "net.ipv4.conf.all.accept_redirects" = 0;
    "net.ipv6.conf.all.accept_redirects" = 0;
    "net.ipv4.conf.all.send_redirects" = 0;
    "net.ipv4.icmp_echo_ignore_broadcasts" = 1;
    "net.ipv4.tcp_syncookies" = 1;
  };

  # Disable rarely used network protocols and legacy filesystems
  boot.blacklistedKernelModules = [
    "dccp"
    "sctp"
    "rds"
    "tipc"
    "cramfs"
    "freevxfs"
    "jffs2"
    "hfs"
    "hfsplus"
    "udf"
  ];
}
```

> [!WARNING]
> Setting `"net.ipv4.conf.all.rp_filter" = 1` (strict reverse-path filtering) drops valid packets on multi-homed routers, WireGuard meshes, or asymmetric BGP paths. On hosts with multiple gateways or VPN tunnels, use `"2"` (loose mode) or configure `networking.firewall.checkReversePath = "loose";`—covered in [Firewall discipline](05-firewall-discipline.md).

## Nix Daemon and Store Boundaries

Any user listed in `nix.settings.trusted-users` can configure arbitrary binary caches, disable sandboxing, or import unsigned NARs—which is functionally equivalent to granting passwordless `root`. Keep `trusted-users` minimal:

```nix
{ ... }:
{
  nix.settings = {
    sandbox = true;
    allowed-users = [ "@wheel" ];
    trusted-users = [ "root" ];
  };
}
```

If you deploy remotely with `nixos-rebuild --target-host` or `deploy-rs` from a CI runner, create a dedicated, key-locked `deploy` user rather than adding human interactive accounts to `trusted-users`.

## SSH and Authentication Lockdown

Disable password authentication, root login, and legacy cryptographic primitives on `services.openssh`:

```nix
{ ... }:
{
  services.openssh = {
    enable = true;
    openFirewall = false; # Open explicitly per interface in firewall config
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
      AllowAgentForwarding = false;
      AllowTcpForwarding = "no";
      X11Forwarding = false;
      MaxAuthTries = 3;
      LoginGraceTime = 30;
      AllowGroups = [ "wheel" ];

      KexAlgorithms = [
        "sntrup761x25519-sha512@openssh.com"
        "mlkem768x25519-sha256"
        "curve25519-sha256"
      ];
      Ciphers = [
        "chacha20-poly1305@openssh.com"
        "aes256-gcm@openssh.com"
      ];
      Macs = [
        "hmac-sha2-512-etm@openssh.com"
        "hmac-sha2-256-etm@openssh.com"
      ];
    };
  };

  # Prevent imperative usermod/passwd drift on production servers
  users.mutableUsers = false;

  # Restrict sudo to wheel members and require passwordless/wheel-only execution
  security.sudo = {
    enable = true;
    execWheelOnly = true;
  };
}
```

For internet-facing SSH bastion hosts, pair this baseline with `services.sshguard.enable = true` (which integrates cleanly with `nftables` without parsing regexes against custom log formats).

## Systemd Service Sandboxing

Many third-party services in `nixpkgs` ship with minimal systemd restrictions so they work across diverse setups. Layer `serviceConfig` hardening onto exposed daemons (reverse proxies, API servers, exporters) to confine them with Linux namespaces, seccomp filters, and capability drops:

```nix
{ ... }:
{
  systemd.services.my-api.serviceConfig = {
    DynamicUser = true;
    StateDirectory = "my-api";
    RuntimeDirectory = "my-api";

    # Filesystem isolation
    ProtectSystem = "strict";
    ProtectHome = true;
    PrivateTmp = true;
    PrivateDevices = true;
    ProtectProc = "invisible";
    ProcSubset = "pid";

    # Privilege & capability drops
    NoNewPrivileges = true;
    CapabilityBoundingSet = "";
    AmbientCapabilities = "";
    LockPersonality = true;
    MemoryDenyWriteExecute = true;

    # Kernel & network restrictions
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectKernelLogs = true;
    ProtectControlGroups = true;
    RestrictNamespaces = true;
    RestrictRealtime = true;
    RestrictSUIDSGID = true;
    RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
    SystemCallArchitectures = "native";
    SystemCallFilter = [ "@system-service" "~@privileged" "~@resources" ];
  };
}
```

### Auditing Exposure Scores

Systemd includes a built-in static analyzer that scores every unit from `0.0` (tightly sandboxed) to `10.0` (unconfined):

```bash
# Fleet overview of all running services
systemd-analyze security

# Detailed breakdown of missing restrictions for a specific unit
systemd-analyze security my-api.service
```

Aim for an exposure score below `2.0` (`SAFE`) on any network-facing daemon.

## Failure Modes and Compatibility Traps

| Setting | Failure Symptom | Cause & Fix |
| :--- | :--- | :--- |
| `MemoryDenyWriteExecute = true` | JIT runtimes (Node.js, Python ctypes, JVM, LuaJIT, Go plugins) segfault at startup | Omit `MemoryDenyWriteExecute` for JIT-based services; keep it for static Go/Rust/C binaries |
| `ProtectSystem = "strict"` | Service fails with `EROFS` (`Read-only file system`) when writing state | Add `StateDirectory = "<name>";` or `ReadWritePaths = [ "/var/lib/<name>" ];` |
| `PrivateDevices = true` | Hardware exporters, GPU workers, or FUSE mounts fail with `ENOENT` on `/dev/*` | Disable `PrivateDevices` or use `DeviceAllow` with specific device nodes |
| `SystemCallFilter = [ "@system-service" "~@privileged" ]` | Process killed with `SIGSYS` (exit status `31/SYS`) | Inspect `coredumpctl` or `journalctl -k` for the blocked syscall and add it explicitly (e.g., `@chown`) |
| `users.mutableUsers = false` | Running `passwd` or `useradd` fails or reverts on next `nixos-rebuild` | Manage all accounts and `hashedPasswordFile` declaratively via Nix and `sops-nix`/`agenix` |

## Apply hardening as a measured profile

A hardening module can reduce attack surface through safer kernel settings, restricted services, and tighter permissions, but an all-at-once profile can break hardware or user workflows. Start with a threat model, review each option's effect, and roll changes out in small generations with console access and a tested rollback path. Separate workstation and server needs, and avoid copying large lists of sysctls without understanding the target kernel and services. Community modules such as nix-mineral are useful review inputs, not a substitute for testing their defaults against the system. References: [NixOS security model and controls](https://nixos.wiki/wiki/Security), [NixOS hardening guide](https://saylesss88.github.io/nix/hardening_NixOS.html), and [nix-mineral scope and caveats](https://github.com/cynicsketch/nix-mineral).

## Restrict access paths and service identities

Defense in depth can start with a default-deny firewall and a private management VPN, then give each network-facing service its own unprivileged account and systemd unit boundary. This limits the damage if one service is compromised and makes its filesystem access easier to reason about. Do not mark a VPN interface as trusted without understanding which ports that choice exposes; explicitly allow the required service ports and validate access from both trusted and untrusted networks. The detailed [paranoid NixOS configuration](https://xeiaso.net/blog/paranoid-nixos-2021-07-18/) is a useful worked example of stacking these controls.
