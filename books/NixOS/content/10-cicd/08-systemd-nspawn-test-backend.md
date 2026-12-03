---
title: systemd-nspawn Test Backend
---

# systemd-nspawn Test Backend

Standard NixOS integration tests (`pkgs.testers.runNixOSTest`) boot full virtual machines under QEMU. While QEMU provides hardware-level isolation and tests custom kernels, initrds, and block devices, it requires `/dev/kvm` for acceptable performance. Hosted container runners, unprivileged CI pods, and nested virtual machines frequently lack `/dev/kvm`, causing QEMU to fall back to software TCG emulation where a single NixOS boot can take several minutes.

`systemd-nspawn` offers an alternative execution model: booting a complete NixOS `system.build.toplevel` closure—including `systemd` as PID 1, D-Bus, journald, and all declared services—inside Linux kernel namespaces and cgroups, sharing the host kernel with near-zero boot overhead.

## QEMU vs. `systemd-nspawn` Execution

Choosing between QEMU (`runNixOSTest`) and `systemd-nspawn` depends on which layer of the OS stack a test must exercise:

| Capability | QEMU (`runNixOSTest`) | `systemd-nspawn` |
| :--- | :--- | :--- |
| Boot time (cold) | 3–10 seconds (with KVM); 60–300s (without KVM) | 0.5–2 seconds |
| Requires `/dev/kvm` | Practically required for CI | No |
| Runs `systemd` as PID 1 | Yes | Yes |
| Tests custom kernel / `stage-1` initrd | Yes | No (shares host kernel) |
| Tests `disko` / LUKS / ZFS / Btrfs | Yes | No |
| Tests systemd units, sockets, `nftables` (netns), services | Yes | Yes (with `--private-network`) |

For application stacks, reverse proxies, databases, and systemd unit hardening (`DynamicUser=`, `ProtectSystem=`, `BindPaths=`), `systemd-nspawn` exercises the exact systemd activation graph without virtualization overhead.

## Booting a NixOS Closure with `systemd-nspawn`

A NixOS configuration's `config.system.build.toplevel` derivation contains the `$toplevel/init` script (which sets up `/etc`, mounts `/run`, and `exec`s `systemd`) and references every package in its closure. Because `systemd-nspawn` can bind-mount `/nix/store` read-only from the host, the container root directory only needs minimal skeleton directories (`/etc`, `/var`, `/run`, `/tmp`) and the `--bind-ro=/nix/store` flag.

### Preparing a Minimal Container Rootfs

A NixOS `toplevel` closure expects `/etc/os-release` (or `/etc/NIXOS`) and writable `/var` and `/run` directories. You can provision an ephemeral rootfs in a temporary directory and boot it directly:

```bash
#!/usr/bin/env bash
set -euo pipefail

TOPLEVEL=$(nix build --no-link --print-out-paths .#nixosConfigurations.app-test.config.system.build.toplevel)
ROOTFS=$(mktemp -d /tmp/nixos-nspawn.XXXXXX)
trap 'rm -rf "$ROOTFS"' EXIT

mkdir -p "$ROOTFS"/{etc,var,run,tmp,proc,sys,dev}
touch "$ROOTFS/etc/NIXOS"

# Boot the NixOS closure in the background with an isolated network namespace
systemd-nspawn \
  --directory="$ROOTFS" \
  --bind-ro=/nix/store \
  --bind-ro=/nix/var/nix/db \
  --private-network \
  --boot \
  --machine=ci-app-test \
  --setenv=container=systemd-nspawn \
  "$TOPLEVEL/init" &

NSPAWN_PID=$!
```

### Configuring the NixOS Guest for Container Mode

Inside the NixOS configuration under test, set `boot.isContainer = true;` (or import `<nixpkgs/nixos/modules/virtualisation/container-config.nix>`). This disables hardware-only units such as kernel module loading, `udev` device triggers, bootloader installation, and swap/filesystem fsck jobs that would otherwise fail inside a container namespace:

```nix
# hosts/app-test/default.nix
{ pkgs, ... }:
{
  boot.isContainer = true;

  # Disable DHCP if using --private-network without veth
  networking.useDHCP = false;
  networking.hostName = "ci-app-test";

  services.postgresql = {
    enable = true;
    package = pkgs.postgresql_16;
    ensureDatabases = [ "appdb" ];
  };

  services.nginx = {
    enable = true;
    virtualHosts."localhost".locations."/".return = "200 'healthy\n'";
  };

  system.stateVersion = "25.05";
}
```

> [!NOTE]
> `boot.isContainer = true;` automatically sets `networking.useHostResolvConf` and suppresses `systemd-udevd` and kernel-parameter sysctl failures that occur when `/proc/sys` is read-only.

## Running Assertions Against the Booted Container

Once `systemd-nspawn` boots `systemd`, wait for `multi-user.target` or specific units using `machinectl shell` or `nsenter` against the container leader PID:

```bash
# Wait for systemd inside the container to finish booting
until machinectl show ci-app-test -p State --value 2>/dev/null | grep -q "running"; do
  sleep 0.2
done

# Wait for target units and run assertions
systemd-run --machine=ci-app-test --pipe --wait \
  systemctl is-system-running --wait

systemd-run --machine=ci-app-test --pipe --wait \
  curl -fsS http://127.0.0.1/

systemd-run --machine=ci-app-test --pipe --wait \
  su - postgres -c "psql -d appdb -c 'SELECT 1;'"

# Shut down cleanly
machinectl poweroff ci-app-test
wait "$NSPAWN_PID" || true
```

Using `systemd-run --machine=<name> --pipe --wait` executes commands inside the container's systemd manager context, preserving stdout/stderr and exit codes directly back to the CI script.

### Declarative `containers.<name>` for Multi-Node Tests

For multi-service topologies on a NixOS CI host (e.g., an app container talking to a database container over a `veth` bridge), NixOS natively manages `systemd-nspawn` instances via `containers.<name>`:

```nix
# declarative-nspawn-topology.nix
{
  containers.db = {
    autoStart = true;
    privateNetwork = true;
    hostAddress = "10.233.1.1";
    localAddress = "10.233.1.2";
    config = { pkgs, ... }: {
      services.postgresql.enable = true;
      networking.firewall.allowedTCPPorts = [ 5432 ];
      system.stateVersion = "25.05";
    };
  };
}
```

`nixos-container run db -- psql ...` or `systemctl start container@db` drives the lifecycle without custom wrapper scripts, though it requires root privileges on a NixOS host running `systemd`.

## CI Runner Requirements and Limitations

Running `systemd-nspawn` inside an existing container (such as a GitHub Actions Docker job or Kubernetes CI pod) imposes strict kernel capability and cgroup requirements:

1. **Cgroup v2 Delegation**: `systemd` as PID 1 requires write access to its own cgroup subtree (`/sys/fs/cgroup`). Unprivileged Docker/Podman containers without `--cgroupns=host` or proper cgroup delegation will fail with `Failed to mount cgroup2` or `Failed to allocate manager object`.
2. **Capabilities**: `systemd-nspawn` needs `CAP_SYS_ADMIN`, `CAP_NET_ADMIN` (for `--private-network`), `CAP_MKNOD`, and `CAP_SYS_CHROOT`. On GitHub Actions `ubuntu-24.04` VM runners (where the job runs directly on the VM host via `sudo`, not inside a stripped container), `systemd-nspawn` works natively.
3. **Host Kernel Coupling**: Because the container shares the host kernel, `sysctl` tuning, kernel module loading (`modprobe`), eBPF programs requiring newer kernel headers, and `stage-1` boot scripts cannot be validated with `systemd-nspawn`. Keep those tests in QEMU-based `runNixOSTest`.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| `Failed to allocate manager object` | Container PID 1 exits immediately on start | Host uses cgroup v1 or CI container lacks cgroup v2 delegation | Run on a cgroup v2 host VM (e.g., `ubuntu-24.04`) or enable `--cgroupns=host` with privileged delegation |
| `Operation not permitted` on mount | `systemd-nspawn` fails inside Docker/Kubernetes CI pod | Pod lacks `CAP_SYS_ADMIN` or seccomp profile blocks `mount`/`clone` | Use a VM-based runner (`ubuntu-24.04` or bare-metal) rather than a restricted Kubernetes pod |
| `udev` or `sysctl` unit failures | `systemctl is-system-running` reports `degraded` | Guest NixOS config lacks `boot.isContainer = true;` | Set `boot.isContainer = true;` in the test NixOS configuration |
| Stale `/var/lib/machines` state | Second CI run fails with `Machine already exists` or old DB data | Container rootfs or machine registration was not cleaned up after failure | Use `mktemp -d` with an `EXIT` trap and run `machinectl terminate` before cleanup |
| Network test passes falsely | Container reaches host loopback or external internet unexpectedly | `--private-network` was omitted, sharing the host network namespace | Always pass `--private-network` (or `--network-veth` for multi-node) in test invocations |
