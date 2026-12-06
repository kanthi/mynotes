---
title: 'Lab H1: Cross-Arch Remote Builder and Harmonia Binary Cache'
---

# Lab H1: Cross-Arch Remote Builder and Harmonia Binary Cache

Workstations and thin CI runners rarely have the CPU cores, RAM, or native `aarch64-linux` hardware required to compile full NixOS closures, custom kernels, or Rust/C++ packages quickly. Offloading builds to a dedicated NixOS build server paired with **Harmonia**—a Rust-based Nix binary cache daemon—turns every build into a shared, signed artifact for the entire fleet.

## Architecture Overview

In this lab topology, a dedicated x86_64 NixOS host (`builder-01`) serves two roles simultaneously:

1. **Cross-architecture remote builder**: Accepts derivations over `ssh-ng://` from laptops and CI runners, executing native `x86_64-linux` builds and QEMU `binfmt_misc` emulated `aarch64-linux` builds.
2. **Signed binary cache**: Runs `harmonia` behind Caddy (or Nginx) with automatic TLS, serving every store path in `builder-01`'s `/nix/store` as signed `.narinfo` and `.nar.zst` responses.

```text
┌──────────────┐   ssh-ng://nixbuild    ┌──────────────────────────────────┐
│ Workstation  │ ─────────────────────▶ │ builder-01 (NixOS)               │
│ or CI Runner │                        │  ├─ nix-daemon (x86_64 + aarch64)│
│              │ ◀───────────────────── │  ├─ /nix/store (signed on fly)   │
└──────────────┘   HTTPS (Harmonia)     │  └─ Harmonia :5000 ◀── Caddy :443│
                                        └──────────────────────────────────┘
```

## Generating Binary Cache Signing Keys

Nix clients refuse to trust unsigned store paths from third-party substituters. Generate an Ed25519 signing keypair on `builder-01` and store the private key outside `/nix/store` with strict permissions:

```bash
# Run on builder-01 as root
sudo mkdir -p /var/lib/harmonia
sudo nix-store --generate-binary-cache-key \
  cache.lab.internal-1 \
  /var/lib/harmonia/cache-priv-key.pem \
  /var/lib/harmonia/cache-pub-key.pem

sudo chown -R harmonia:harmonia /var/lib/harmonia
sudo chmod 0400 /var/lib/harmonia/cache-priv-key.pem
sudo chmod 0444 /var/lib/harmonia/cache-pub-key.pem

cat /var/lib/harmonia/cache-pub-key.pem
# Example output: cache.lab.internal-1:8xK9vP2m...==
```

> [!CAUTION]
> Never commit `cache-priv-key.pem` to Git or place it inside a Nix expression that copies it into `/nix/store`. Everything in `/nix/store` is world-readable by any local user. Provision it imperatively on the host or decrypt it at boot with `sops-nix` or `agenix`.

## Configuring `builder-01` (Cross-Arch + Harmonia)

On `builder-01`, enable `binfmt_misc` emulation for `aarch64-linux`, configure a dedicated restricted `nixbuild` account (see [Builder Factory and Restricted SSH](04-builder-factory-and-restricted-ssh.md) for SSH key hardening), and enable `services.harmonia`.

```nix
# hosts/builder-01/default.nix
{ config, pkgs, ... }:

{
  # Enable QEMU user-mode emulation so x86_64-linux can build aarch64-linux derivations
  boot.binfmt.emulatedSystems = [ "aarch64-linux" ];

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    extra-platforms = [ "aarch64-linux" "i686-linux" ];

    # Only grant trusted-users to the restricted remote builder account if
    # clients need to send unsigned inputs or custom substituters.
    # Understand that trusted-users is effectively root-equivalent on Nix.
    trusted-users = [ "root" "nixbuild" ];

    # Keep build outputs around long enough for clients to fetch them
    min-free = 20 * 1024 * 1024 * 1024; # 20 GiB
    max-free = 60 * 1024 * 1024 * 1024; # 60 GiB
  };

  nix.gc = {
    automatic = true;
    dates = "daily";
    options = "--delete-older-than 14d";
  };

  # Dedicated unprivileged user for incoming ssh-ng:// builds
  users.users.nixbuild = {
    isSystemUser = true;
    group = "nixbuild";
    shell = pkgs.bashInteractive;
    openssh.authorizedKeys.keys = [
      "restrict,command=\"nix-daemon --stdio\" ssh-ed25519 AAAA... workstation-builder-key"
    ];
  };
  users.groups.nixbuild = { };

  # Harmonia binary cache daemon
  services.harmonia = {
    enable = true;
    signKeyPaths = [ "/var/lib/harmonia/cache-priv-key.pem" ];
    settings = {
      bind = "127.0.0.1:5000";
      workers = 8;
      max_connection_rate = 256;
      priority = 30; # Lower number = higher priority than cache.nixos.org (40)
    };
  };

  # Reverse proxy Harmonia over HTTPS
  services.caddy = {
    enable = true;
    virtualHosts."cache.lab.internal" = {
      extraConfig = ''
        reverse_proxy 127.0.0.1:5000 {
          # Stream NARs immediately without buffering multi-GB closures in Caddy
          flush_interval -1
        }
      '';
    };
  };

  networking.firewall.allowedTCPPorts = [ 443 ];
}
```

### Why `priority = 30` Matters

`cache.nixos.org` advertises a default `Priority: 40` in its `/nix-cache-info` endpoint. Setting `priority = 30` on Harmonia causes Nix clients to query your local LAN/private cache first. Because Harmonia serves directly from `builder-01`'s `/nix/store` without pre-uploading to S3, every derivation built on `builder-01` is immediately available to all clients at local network speeds.

## Configuring Clients to Use the Builder and Cache

On workstations or CI runners, configure `nix.buildMachines` for remote building and `substituters` / `trusted-public-keys` for Harmonia.

```nix
# modules/remote-client.nix
{ ... }:

{
  nix = {
    distributedBuilds = true;

    buildMachines = [
      {
        hostName = "builder-01.lab.internal";
        sshUser = "nixbuild";
        sshKey = "/etc/nix/builder_ed25519";
        systems = [ "x86_64-linux" "aarch64-linux" ];
        maxJobs = 16;
        speedFactor = 4;
        supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
        mandatoryFeatures = [ ];
      }
    ];

    settings = {
      # CRITICAL: Let builder-01 fetch upstream inputs directly from cache.nixos.org
      # instead of forcing the laptop to download and upload them over SSH.
      builders-use-substitutes = true;

      substituters = [
        "https://cache.lab.internal"
        "https://cache.nixos.org"
      ];
      trusted-public-keys = [
        "cache.lab.internal-1:8xK9vP2m...=="
        "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      ];

      # Prevent clients from caching 404s for 1 hour while a build is still in flight
      narinfo-cache-negative-ttl = 10;
    };
  };
}
```

> [!TIP]
> Always set `builders-use-substitutes = true` on clients. Without it, your laptop downloads hundreds of megabytes of build dependencies from `cache.nixos.org` and re-uploads them over `ssh-ng://` to `builder-01` before the build even starts.

## Verification and End-to-End Test

After rebuilding `builder-01` and the client, verify both the SSH builder channel and the HTTPS Harmonia cache:

```bash
# 1. Verify SSH connectivity to the builder's nix-daemon
nix store ping --store "ssh-ng://nixbuild@builder-01.lab.internal?ssh-key=/etc/nix/builder_ed25519"

# 2. Verify Harmonia cache metadata and signature key
curl -fsSL https://cache.lab.internal/nix-cache-info
# Expected:
# StoreDir: /nix/store
# WantMassQuery: 1
# Priority: 30

# 3. Trigger a cross-arch aarch64-linux build from an x86_64-linux client
nix build nixpkgs#legacyPackages.aarch64-linux.hello \
  --rebuild \
  --max-jobs 0

# 4. Confirm the resulting store path is served and signed by Harmonia
OUT_PATH=$(nix path-info nixpkgs#legacyPackages.aarch64-linux.hello)
HASH=$(basename "$OUT_PATH" | cut -d- -f1)
curl -fsSL "https://cache.lab.internal/${HASH}.narinfo"
```

Passing `--max-jobs 0` forces the local client to delegate the build to `nix.buildMachines` rather than attempting local execution.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **`narinfo` 404 persists for 1 hour** | Nix caches negative `.narinfo` lookups (`narinfo-cache-negative-ttl` defaults to 3600s). If a client queries before `builder-01` finishes, it refuses to retry. | Set `narinfo-cache-negative-ttl = 10` on clients or pass `--refresh` when retrying. |
| **QEMU `binfmt_misc` hangs or crashes** | User-mode QEMU emulation can hit futex/signal edge cases in Go, Node, or Chromium builds. | Use native `aarch64-linux` hardware (e.g., Ampere/Oracle/Raspberry Pi 5) for heavy ARM64 workloads and reserve `binfmt` for small packages. |
| **SSH Host Key Verification Failure** | `nix-daemon` runs as `root` on the client and reads `/root/.ssh/known_hosts`, not your user's `~/.ssh/known_hosts`. | Populate `programs.ssh.knownHosts."builder-01.lab.internal".publicKey` declaratively in NixOS. |
| **Disk Exhaustion on `builder-01`** | Every remote build lands in `builder-01`'s `/nix/store` without automatic cleanup. | Configure `nix.gc.automatic = true` and `min-free` / `max-free` thresholds; Harmonia stops serving paths only after GC deletes them. |
| **Unauthorized Root Escalation via Builder** | Adding untrusted developers to `trusted-users` lets them pass custom `--option` flags or unsigned NARs to `nix-daemon`. | Restrict `nixbuild` SSH keys with `command="nix-daemon --stdio"` and only grant `trusted-users` to vetted CI/operator keys. |
