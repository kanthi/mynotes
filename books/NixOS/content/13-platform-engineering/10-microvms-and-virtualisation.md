---
title: Lightweight MicroVMs with microvm.nix
---

# Lightweight MicroVMs with microvm.nix

`microvm.nix` turns standard NixOS configurations into hardware-isolated KVM virtual machines that boot in under a second and share the host's `/nix/store` read-only. Unlike Linux containers, which share the host kernel and rely on namespaces and cgroups for isolation, MicroVMs run an independent guest kernel inside a minimal Virtual Machine Monitor (VMM), eliminating container-escape attack surfaces while avoiding the disk bloat of traditional VM images.

## Hypervisor Selection and Trade-Offs

`microvm.nix` abstracts over multiple VMM backends via `microvm.hypervisor`. Selecting the right hypervisor depends on whether you need `virtiofs` store sharing, live memory ballooning, or minimal VMM attack surface.

| Hypervisor | Startup Latency | `/nix/store` Sharing | Typical Use Case |
| :--- | :--- | :--- | :--- |
| `cloud-hypervisor` | ~300–600 ms | `virtiofs` (via `virtiofsd`) | General-purpose production workloads, hotplug, memory ballooning |
| `firecracker` | ~150–300 ms | Disk image (`squashfs`/`erofs`) | Multi-tenant untrusted code execution; minimal Rust VMM attack surface |
| `qemu` | ~800–1500 ms | `virtiofs` or `9p` | Debugging, PCI/GPU passthrough, legacy device emulation |
| `crosvm` | ~300–500 ms | `virtiofs` | Sandboxed workloads with strict seccomp-jailed devices |

> [!NOTE]
> `firecracker` intentionally omits `virtiofs` support to keep its device model minimal. When using `firecracker`, `microvm.nix` packs the guest's `/nix/store` closure into a read-only `squashfs` or `erofs` image instead of sharing the host store live.

## Host and Guest Flake Configuration

A declarative host configuration imports `microvm.nixosModules.host` and declares each guest under `microvm.vms.<name>`. Each guest is a full NixOS system evaluated with `microvm.nixosModules.microvm`.

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    microvm = {
      url = "github:astro/microvm.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, microvm, ... }: {
    nixosConfigurations.vm-host-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        microvm.nixosModules.host
        ./host-networking.nix
        ({ pkgs, ... }: {
          networking.hostName = "vm-host-01";
          microvm.vms.ingress-proxy = {
            autostart = true;
            config = {
              imports = [ microvm.nixosModules.microvm ];

              networking.hostName = "ingress-proxy";
              microvm = {
                hypervisor = "cloud-hypervisor";
                vcpu = 2;
                mem = 1024; # MiB

                # Share host /nix/store read-only via virtiofs
                shares = [
                  {
                    proto = "virtiofs";
                    tag = "ro-store";
                    source = "/nix/store";
                    mountPoint = "/nix/.ro-store";
                  }
                  {
                    proto = "virtiofs";
                    tag = "proxy-state";
                    source = "/var/lib/microvms/ingress-proxy/state";
                    mountPoint = "/var/lib/caddy";
                  }
                ];

                # Optional writable overlay on top of /nix/.ro-store
                writableStoreOverlay = "/nix/.rw-store";

                interfaces = [
                  {
                    type = "tap";
                    id = "vm-ingress0";
                    mac = "02:00:00:00:01:01";
                  }
                ];
              };

              # Guest networking via systemd-networkd
              systemd.network = {
                enable = true;
                networks."10-eth0" = {
                  matchConfig.Name = "e*";
                  address = [ "10.88.0.10/24" ];
                  gateway = [ "10.88.0.1" ];
                  dns = [ "10.88.0.1" ];
                };
              };

              services.caddy = {
                enable = true;
                virtualHosts."app.internal".extraConfig = ''
                  respond "hello from microvm"
                '';
              };

              system.stateVersion = "25.05";
            };
          };
        })
      ];
    };
  };
}
```

## Host Bridge and TAP Networking

On the host, attach guest TAP interfaces to a `systemd-networkd` bridge so MicroVMs get isolated L2 connectivity and explicit firewalling at the host boundary:

```nix
# host-networking.nix
{ ... }: {
  systemd.network = {
    enable = true;
    netdevs."10-vmbr0".netdevConfig = {
      Kind = "bridge";
      Name = "vmbr0";
    };
    networks."10-vmbr0" = {
      matchConfig.Name = "vmbr0";
      address = [ "10.88.0.1/24" ];
      networkConfig = {
        ConfigureWithoutCarrier = true;
      };
    };
    networks."20-vm-taps" = {
      matchConfig.Name = "vm-*";
      networkConfig.Bridge = "vmbr0";
    };
  };

  networking.nat = {
    enable = true;
    internalInterfaces = [ "vmbr0" ];
    externalInterface = "eth0";
  };

  networking.firewall.trustedInterfaces = [ "vmbr0" ];
}
```

> [!TIP]
> Keep `networking.firewall.trustedInterfaces` unset for `vmbr0` in zero-trust environments. Instead, write explicit `networking.nftables.ruleset` rules permitting only DNS, NTP, and specific upstream ports from `10.88.0.0/24` so a compromised guest cannot probe host management services.

## Storage Patterns and Persistence

MicroVMs work best with an ephemeral root filesystem (`tmpfs`) and explicit persistence only for stateful directories:

- **Shared `virtiofs` directory**: Fast, requires no fixed disk pre-allocation, and makes host-side backups (`restic`, ZFS snapshots) trivial. Ensure host directory ownership matches the guest UID/GID.
- **Raw or QCOW2 block volumes**: Declared via `microvm.volumes`:

```nix
{
  microvm.volumes = [
    {
      image = "/var/lib/microvms/db-01/pgdata.img";
      mountPoint = "/var/lib/postgresql";
      size = 20480; # MiB
      fsType = "ext4";
      autoCreate = true;
    }
  ];
}
```

Block volumes isolate guest filesystem metadata from the host kernel, which is safer for untrusted guests and avoids `virtiofsd` file-descriptor pressure on database workloads.

## Lifecycle Management on the Host

`microvm.nix` registers each declared VM as a systemd service (`microvm@<name>.service`) and registers its closure as a host GC root so host garbage collection never deletes paths needed by a running VM.

```bash
# Inspect all declared MicroVMs and their state
microvm -l

# Start, stop, or inspect logs for a specific MicroVM
sudo systemctl status microvm@ingress-proxy.service
sudo journalctl -u microvm@ingress-proxy.service -f

# Attach to the serial console (use Ctrl-] or hypervisor-specific escape)
sudo microvm -c ingress-proxy
```

## Failure-Mode Analysis

| Failure Mode | Root Cause | Symptom | Resolution |
| :--- | :--- | :--- | :--- |
| Guest fails to boot with `virtiofsd` `EMFILE` | Guest workload opens more files than `virtiofsd`'s default `RLIMIT_NOFILE` | I/O errors inside guest `/nix/store` or shared state directory | Increase `LimitNOFILE` on `microvm-virtiofsd@<name>.service` or switch heavy I/O to a block `volume` |
| Host GC breaks a running MicroVM | Imperatively started VM (`microvm -r`) without an active GC root on its store paths | Guest hits missing shared library or binary in `/nix/.ro-store` | Declare VMs in the host's NixOS config (`microvm.vms.<name>`) so `microvm.nix` maintains GC roots |
| TAP interface fails to enslave to `vmbr0` | Interface ID exceeds Linux's 15-character `IFNAMSIZ` limit | `systemd-networkd` or VMM fails creating TAP device | Keep `microvm.interfaces.*.id` under 15 characters (e.g., `vm-api01`) |
| `cloud-hypervisor` refuses to start | Host `/dev/kvm` missing or host user lacks `kvm` group access | `KVM_CREATE_VM` permission denied in unit logs | Enable nested virtualization (`kvm_intel`/`kvm_amd`) and verify `/dev/kvm` permissions |
| Guest hangs during shutdown | Guest lacks ACPI poweroff handler or systemd-shutdown stalls on network mount | `systemctl stop microvm@<name>` waits until `TimeoutStopSec` and sends `SIGKILL` | Ensure `microvm.nix` guest module is imported (configures `acpid`/poweroff) and avoid hung NFS mounts |

## Declarative libvirt domains and host lifecycle

A libvirt domain can be represented as Nix data and applied alongside the host configuration, which brings VM definitions, networks, and storage pools into version control. The declarative model helps detect drift, but the hypervisor still owns mutable disk state; back up guest disks and test changes that replace or resize devices. Keep the host's `libvirtd` privilege boundary and bridge configuration explicit, and avoid committing credentials or private keys into domain XML or the Nix store. NixVirt is one implementation of this model: [NixVirt domain management](https://github.com/AshleyYakeley/NixVirt).

## Choosing a virtualization control plane

Proxmox offers an integrated appliance experience for cluster management, storage, and VM lifecycle; NixOS with Incus or libvirt offers a configuration-as-code workflow with more direct ownership of the host. A migration changes operational responsibilities as well as syntax: inventory guest storage, network bridges, backup jobs, device passthrough, and recovery before moving workloads. Incus is a useful option for managing system containers and VMs, but it is not a drop-in replacement for every Proxmox cluster feature. For development and service isolation, microvm.nix can keep guest definitions in a flake and run them under a selected local VMM. References: [a Proxmox-to-Incus migration](https://www.nijho.lt/post/proxmox-to-nixos/) and [microvm.nix overview](https://cyberus-technology.de/en/articles/microvm-nix).

## Appliance guests and bridged networking

A headless appliance such as Home Assistant OS can run as a VM managed from a NixOS host. A bridged interface gives the guest its own LAN identity, which may be necessary for local discovery protocols; a NAT-only guest can make those protocols harder to use. USB device passthrough also couples the guest to a particular host device and needs stable device selection after reboot. Keep the VM disk and snapshots in the backup plan, and verify console access before relying on the appliance for home automation. Reference: [a headless Home Assistant VM on NixOS](https://myme.no/posts/2021-11-25-nixos-home-assistant.html).

Additional references: [microvm.nix documentation](https://astro.github.io/microvm.nix/).
