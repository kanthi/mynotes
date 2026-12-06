---
title: A Builder That Sleeps
---

# A Builder That Sleeps

Dedicated Nix build machines consume significant idle power when left running 24/7, especially in homelabs or small engineering teams where builds happen in bursts. A sleeping builder solves this by suspending to RAM (`S3` or `s2idle`) whenever no builds are active, waking on demand via Wake-on-LAN (WoL) when a workstation or CI runner requests a remote build, and holding a `systemd-inhibit` lock for the entire duration of active `nix-daemon` work.

## Architecture of an On-Demand Builder

A reliable sleeping builder requires four coordinated mechanisms:

1. **Network Wake**: The NIC remains powered in `S3` sleep and listens for a WoL magic packet (`ethtool` `wol g`).
2. **Pre-Build Wake Wrapper**: The client (or an always-on jump host/router) sends the magic packet and waits for TCP port 22 before Nix initiates `ssh-ng://`.
3. **Sleep Inhibition**: While `nix-daemon` or an SSH build session is active, the builder holds a `systemd-logind` sleep inhibitor so idle timeouts never suspend the host mid-derivation.
4. **Idle Suspend**: Once all `nix-daemon` worker processes exit and a grace period elapses, the builder suspends cleanly.

```text
Client (Workstation / CI)                  Builder (Sleeping Host)
─────────────────────────                  ───────────────────────
1. nix-wake-build
   ├─ send WoL magic packet ─────────────► NIC wakes host from S3
   └─ poll port 22 until ready ──────────► sshd + nix-daemon up
2. nix build --builders "ssh-ng://..." ──► nix-daemon spawns workers
                                           Inhibitor blocks suspend
3. Build finishes, SSH closes ───────────► Grace timer (e.g. 10 min)
                                           No active workers -> suspend
```

## Step 1: Configuring the NixOS Builder Host

On the builder machine, enable Wake-on-LAN on the physical Ethernet interface, allow a dedicated unprivileged `nixremote` SSH user to talk to `nix-daemon`, and configure `systemd-logind` to suspend only when idle and uninhibited.

```nix
{ config, pkgs, lib, ... }:

{
  # Dedicated unprivileged user for incoming ssh-ng:// connections
  users.users.nixremote = {
    isSystemUser = true;
    group = "nixremote";
    shell = pkgs.bashInteractive;
    openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAA... workstation-builder-key"
    ];
  };
  users.groups.nixremote = {};

  # Allow nixremote to submit builds to nix-daemon
  nix.settings = {
    trusted-users = [ "root" "nixremote" ];
    max-jobs = "auto";
    cores = 0; # use all cores per job
  };

  # Enable Wake-on-LAN on the primary NIC (replace enp3s0 with your interface)
  networking.interfaces.enp3s0.wakeOnLan.enable = true;

  # Optional: serve built paths directly over HTTP while awake
  services.harmonia = {
    enable = true;
    signKeyPaths = [ "/var/lib/harmonia/cache-priv-key.pem" ];
  };
  networking.firewall.allowedTCPPorts = [ 22 5000 ];
}
```

> [!CAUTION]
> Verify in your motherboard's UEFI/BIOS settings that **Wake on LAN** (or **Power On By PCI-E**) is enabled and **ErP Ready / Deep Sleep** is disabled; otherwise, the NIC loses standby power in `S3` and will ignore magic packets.

## Step 2: Preventing Mid-Build Suspend with Inhibitors

`systemd-logind`'s built-in `IdleAction=suspend` only tracks interactive TTY/graphical sessions—it does not know that an `ssh-ng://` `nix-daemon` child process is compiling LLVM. Without an explicit inhibitor, a long build will be killed mid-flight when the idle timer expires.

A clean, race-free pattern is a small systemd timer/service on the builder that checks for active `nix-daemon` worker processes (`nix-daemon --stdio` or child processes of `nix-daemon.service`) and active SSH sessions. When none are present for a grace window (for example, 10 minutes), it triggers `systemctl suspend`:

```nix
{ config, pkgs, ... }:

{
  systemd.services.idle-suspend-builder = {
    description = "Suspend builder when no nix-daemon builds or SSH sessions are active";
    path = with pkgs; [ procps systemd openssh ];
    serviceConfig = {
      Type = "oneshot";
    };
    script = ''
      STAMP_FILE=/run/builder-last-active
      GRACE_SECONDS=600
      NOW=$(date +%s)

      # Check for active nix-daemon child workers (actual builds/substitutions)
      DAEMON_PID=$(systemctl show -p MainPID --value nix-daemon.service)
      HAS_WORKERS=0
      if [ -n "$DAEMON_PID" ] && [ "$DAEMON_PID" != "0" ]; then
        if pgrep -P "$DAEMON_PID" >/dev/null 2>&1; then
          HAS_WORKERS=1
        fi
      fi

      # Also stay awake if an administrator has an interactive SSH session
      HAS_SSH=$(who | wc -l)

      if [ "$HAS_WORKERS" -eq 1 ] || [ "$HAS_SSH" -gt 0 ]; then
        echo "$NOW" > "$STAMP_FILE"
        exit 0
      fi

      if [ ! -f "$STAMP_FILE" ]; then
        echo "$NOW" > "$STAMP_FILE"
        exit 0
      fi

      LAST_ACTIVE=$(cat "$STAMP_FILE")
      IDLE_FOR=$((NOW - LAST_ACTIVE))

      if [ "$IDLE_FOR" -ge "$GRACE_SECONDS" ]; then
        rm -f "$STAMP_FILE"
        systemctl suspend
      fi
    '';
  };

  systemd.timers.idle-suspend-builder = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnBootSec = "10min";
      OnUnitActiveSec = "1min";
      Unit = "idle-suspend-builder.service";
    };
  };
}
```

Writing `/run/builder-last-active` (on `tmpfs`) guarantees that after waking from sleep, the file is reset or refreshed, giving clients a full 10-minute grace window to connect and start their build.

## Step 3: Client-Side Wake-and-Build Integration

On the client workstation, Nix's remote builder configuration lives in `/etc/nix/machines` or `nix.buildMachines`. Because Nix itself does not send WoL packets before opening `ssh-ng://`, wrap your build invocation or configure an SSH `ProxyCommand` that wakes the builder if port 22 is unreachable.

Using an SSH `Match` block in `/root/.ssh/config` (since `nix-daemon` runs remote builds as `root` on the client) makes waking transparent to `nix build`, `nixos-rebuild`, and `nh`:

```nix
# Client NixOS configuration
{ config, pkgs, ... }:

let
  wakeBuilder = pkgs.writeShellScript "wake-builder" ''
    set -euo pipefail
    HOST="$1"
    PORT="$2"
    MAC="aa:bb:cc:dd:ee:ff"

    if ! ${pkgs.netcat}/bin/nc -z -w 1 "$HOST" "$PORT" 2>/dev/null; then
      ${pkgs.wakeonlan}/bin/wakeonlan "$MAC" >/dev/null
      for _ in $(seq 1 30); do
        if ${pkgs.netcat}/bin/nc -z -w 1 "$HOST" "$PORT" 2>/dev/null; then
          break
        fi
        sleep 1
      done
    fi

    exec ${pkgs.netcat}/bin/nc "$HOST" "$PORT"
  '';
in
{
  nix.distributedBuilds = true;
  nix.settings.builders-use-substitutes = true;

  nix.buildMachines = [
    {
      hostName = "builder.lan";
      sshUser = "nixremote";
      sshKey = "/root/.ssh/id_ed25519_builder";
      system = "x86_64-linux";
      maxJobs = 16;
      speedFactor = 4;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
    }
  ];

  programs.ssh.extraConfig = ''
    Host builder.lan
      ProxyCommand ${wakeBuilder} %h %p
      ConnectTimeout 35
  '';
}
```

> [!TIP]
> Always set `nix.settings.builders-use-substitutes = true;`. Without it, your client uploads already-cached build dependencies over the LAN instead of letting the builder fetch them directly from `cache.nixos.org`.

## Testing the Wake and Sleep Cycle

Verify WoL and SSH readiness manually before relying on automated builds:

```bash
# On the builder: confirm wol g (MagicPacket) is active
sudo ethtool enp3s0 | grep -i wake-on

# Suspend the builder, then test waking it from the client
sudo ssh root@builder.lan systemctl suspend
sleep 5
ssh -i /root/.ssh/id_ed25519_builder nixremote@builder.lan "nix store ping --store daemon"
```

When `nix store ping --store daemon` succeeds after a ~3–8 second wake delay, run a remote build test:

```bash
nix build nixpkgs#hello --rebuild --max-jobs 0
```

Setting `--max-jobs 0` forces Nix to offload the build to the remote builder rather than building locally.

## Failure Modes and Edge Cases

| Failure Mode | Cause | Mitigation |
| :--- | :--- | :--- |
| **WoL fails across VLANs or VPN** | Layer-2 magic packets (`ff:ff:ff:ff:ff:ff`) do not cross L3 routers or WireGuard tunnels. | Run a tiny always-on relay (router or Raspberry Pi) on the builder's L2 broadcast domain and trigger `wakeonlan` via SSH on that relay inside `ProxyCommand`. |
| **Client falls back to local build silently** | `ConnectTimeout` expired before the builder finished waking from disk/RAM, or SSH host key changed. | Increase `ConnectTimeout` to 35–45 seconds, pre-populate `/root/.ssh/known_hosts`, and verify `ProxyCommand` works as `root` (`sudo ssh builder.lan`). |
| **Builder sleeps while Harmonia serves cache** | Client finished building on the builder and is still downloading closures over HTTP port 5000. | Extend the idle check script to also inspect active TCP connections on port 5000 (`ss -tn state established '( sport = :5000 )'`). |
| **NIC loses `wol g` after power outage** | Some Realtek/Intel NICs reset WoL flags after AC loss. | Declaratively enable `networking.interfaces.<if>.wakeOnLan.enable = true;` in NixOS so systemd-networkd/ethtool reapplies `wol g` on every boot. |
