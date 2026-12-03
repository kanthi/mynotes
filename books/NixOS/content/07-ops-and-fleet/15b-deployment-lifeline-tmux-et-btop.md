---
title: 'Deployment Lifeline and Rapid Patching: Spare Tunnels, Eternal Terminal, tmux, and btop'
---

# Deployment Lifeline and Rapid Patching: Spare Tunnels, Eternal Terminal, tmux, and btop

Applying a NixOS configuration over an interactive SSH session can sever the very transport carrying your shell. Reloading `nftables`, cycling `systemd-networkd`, restarting `sshd`, or exhausting RAM during a local `nix build` will drop a standard TCP-backed SSH connection mid-activation, leaving the operator blind while `switch-to-configuration` is still running. A production deployment lifeline combines an out-of-band network path, a session-surviving transport (`et`), a server-side terminal multiplexer (`tmux`), real-time resource telemetry (`btop`), and an automated dead-man rollback timer.

## Why standard SSH drops during activation

Standard OpenSSH binds a single stateful TCP socket directly to a shell process. Several routine NixOS activation steps break that assumption:

- **Firewall and routing reloads**: `nixos-rebuild switch` restarts `nftables.service` or `firewall.service`, or reconfigures interfaces via `systemd-networkd`. Even a brief state-table flush drops established TCP flows if conntrack state is invalidated or the source route shifts.
- **`sshd` unit restarts**: Changing `services.openssh.settings` restarts `sshd.service`. While existing forked session processes usually survive a daemon restart, any `Match` block change, PAM stack reload, or `systemd` slice adjustment can terminate active user sessions if `KillMode` or socket activation changes.
- **Laptop roaming and sleep**: Deploying from a workstation over Wi-Fi or a VPN causes the client IP to change or the TCP keepalive timer to expire, tearing down the remote shell and sending `SIGHUP` to foreground `nixos-rebuild` or `nh os switch` jobs.
- **Memory pressure during builds**: Building large closures locally on a small VPS can trigger `systemd-oomd` or the kernel OOM killer, targeting the SSH session's user slice before the `nix-daemon` slice.

> [!CAUTION]
> Never run `nixos-rebuild switch` directly inside a bare SSH login shell on a remote host. A `SIGHUP` mid-activation can leave `/etc` partially switched or services stopped before the new generation's `systemd` units finish starting.

## Spare out-of-band tunnels

Before modifying firewall rules, SSH daemon settings, or primary interface addressing, establish a second, independent control path that does not share the fate of the primary interface.

| Lifeline layer | Mechanism | Survives primary NIC / firewall change |
| :--- | :--- | :--- |
| Secondary SSH jump | Separate management VLAN or IPv6 link-local | Yes, if bound to a separate interface |
| Mesh overlay | WireGuard / Tailscale on a dedicated UDP port | Yes, if `allowedUDPPorts` keeps the overlay port open |
| Serial / BMC console | Out-of-band IPMI SOL, iDRAC, or cloud serial console | Always; independent of OS network stack |

Declare a dedicated management overlay or emergency SSH listener in NixOS so it is never accidentally removed by a host-specific firewall rule:

```nix
# modules/lifeline-network.nix
{ config, lib, ... }:
{
  networking.firewall.interfaces."wg-mgmt" = {
    allowedTCPPorts = [ 22 2022 ];
  };

  # Keep the WireGuard UDP port open even if host firewall rules tighten
  networking.firewall.allowedUDPPorts = [ 51820 ];
}
```

When deploying from a workstation, open a second terminal over the out-of-band path (`ssh -J bastion root@10.200.0.10` or serial console) and tail the journal before triggering the switch on the primary session:

```bash
journalctl -f -u systemd-networkd -u nftables -u sshd
```

## Eternal Terminal for resilient remote shells

[Eternal Terminal (`et`)](https://eternalterminal.dev/) is a remote shell transport that layers a persistent session protocol over TCP, authenticating through SSH on initial handshake and automatically reconnecting when the client IP changes or the network drops. Unlike `mosh`, `et` preserves native terminal scrollback, supports `tmux -CC` control mode, and forwards SSH agents over TCP without requiring a wide UDP port range.

Enable `et` declaratively on NixOS servers:

```nix
# modules/eternal-terminal.nix
{ config, lib, ... }:
{
  services.eternal-terminal = {
    enable = true;
    port = 2022;
    verbosity = 0;
  };

  networking.firewall.allowedTCPPorts = [ 2022 ];
}
```

Connect from the operator workstation using standard SSH host aliases in `~/.ssh/config`:

```bash
# Connect via Eternal Terminal (authenticates via SSH, reconnects on port 2022)
et ops@prod-edge-01.example.net

# Pass SSH jump-host or identity flags after --
et ops@10.200.0.10 -- -i ~/.ssh/id_ed25519_ops -J bastion
```

> [!NOTE]
> `et` requires TCP port `2022` (or your configured `services.eternal-terminal.port`) to be reachable directly from the client or via an SSH tunnel. If an intermediate corporate firewall blocks non-443/22 outbound TCP, fall back to `tmux` inside an SSH session over the bastion.

## Persistent server-side sessions with tmux

`et` keeps the transport alive across network flaps, while `tmux` ensures the deployment process itself never receives `SIGHUP` even if the client machine reboots or `etserver` is restarted.

Configure `tmux` system-wide on NixOS with generous scrollback and sensible defaults for headless ops:

```nix
# modules/tmux.nix
{ pkgs, ... }:
{
  programs.tmux = {
    enable = true;
    clock24 = true;
    historyLimit = 50000;
    terminal = "tmux-256color";
    extraConfig = ''
      set -g mouse on
      set -g set-clipboard on
      set -g detach-on-destroy off
      set -sg escape-time 10
    '';
  };
}
```

If you run `tmux` as a non-root user and elevate with `sudo`, `systemd-logind` kills user processes on logout unless lingering is enabled for that operator account:

```nix
users.users.ops.linger = true;
```

Start or attach to a named deployment session before running any rebuild:

```bash
tmux new-session -A -s deploy
```

Inside `deploy`, split the window so one pane runs the build/switch and the second pane monitors logs or `btop`.

## Real-time telemetry with btop

During a heavy NixOS evaluation or source build, CPU saturation, swap thrashing, or a full `/nix/store` partition can stall a host silently. `btop` provides low-overhead visibility into per-core load, memory/swap pressure, ZFS/Btrfs/NVMe I/O wait, and network throughput inside a `tmux` pane.

Install `btop` in `environment.systemPackages`:

```nix
environment.systemPackages = with pkgs; [
  btop
  ethtool
  tmux
];
```

Launch `btop` with a 1-second update interval in an adjacent `tmux` pane before starting a local build:

```bash
btop --utf-force -p 1
```

Watch three failure signals in `btop` during a deploy:

1. **Swap rising rapidly with high `iowait`**: `nix-daemon` build jobs (`max-jobs` / `cores`) are exceeding available RAM. Interrupt the build (`Ctrl+C`) and re-run with `--max-jobs 1 --cores 2`, or offload builds to a remote builder.
2. **Disk usage hitting 98–100% on `/` or `/nix`**: Evaluation or closure download will fail with `ENOSPC`. Run `nix store gc --max 10G` or prune old generations before retrying.
3. **RX/TX dropping to 0 B/s on the primary interface**: A firewall or `systemd-networkd` reload isolated the host; switch immediately to the out-of-band tunnel.

## Rapid patching and dead-man rollback timers

When you must apply an emergency hotfix directly on a host without `deploy-rs` `magicRollback` (see [deploy-rs](03-deploy-rs.md)), combine `nixos-rebuild test` with a `systemd-run` dead-man timer. `nixos-rebuild test` activates the new configuration without writing a boot entry, and the transient `systemd` timer automatically reverts to the previous generation if you lose connectivity and fail to cancel it.

Run the dead-man timer before activating any risky network, SSH, or firewall change:

```bash
# Schedule an automatic rollback in 120 seconds
PREV_SYSTEM=$(readlink -f /run/current-system)
sudo systemd-run --unit=emergency-rollback --on-active=120s \
  "$PREV_SYSTEM/bin/switch-to-configuration" test

# Apply the candidate configuration without updating the bootloader
sudo nixos-rebuild test --flake .#prod-edge-01

# If connectivity holds, cancel the rollback timer and persist the boot entry
sudo systemctl stop emergency-rollback.timer
sudo nixos-rebuild switch --flake .#prod-edge-01
```

> [!WARNING]
> An emergency patch applied directly on a host creates configuration drift until it is committed to your Git repository. Once the host is stable, commit the fix, push to your flake remote, and verify with a clean remote deploy or [closure diff](15c-nix-diff-between-revisions.md).
