# Declarative Testing and Fleet Deployment

Package-level unit tests verify individual binaries in isolation, yet production distribution failures almost always occur at system boundaries: an `initramfs` script racing `udev`, a `systemd` unit ordering cycle, a `nftables` rule dropping loopback traffic, or a kernel sysctl breaking a container runtime. Declarative distributions solve this by treating the entire multi-machine OS topology as a buildable, sandboxed test artifact before a single byte reaches production hardware.

## Sandboxed VM Integration Testing with `runNixOSTest`

NixOS integrates QEMU-based system testing directly into the build graph via `pkgs.testers.runNixOSTest`. Rather than building and copying multi-gigabyte disk images for every test run, the test harness exposes the host's `/nix/store` read-only into each guest VM using `virtio-9p` (or `erofs`/squashfs images for rootfs-less boots) and mounts a writable `tmpfs` over `/`. Because the guest executes binaries directly from the host's immutable store, spinning up a three-node cluster takes seconds.

A Python test driver orchestrates the VMs over a `virtio-serial` backdoor socket, allowing the test script to run shell commands inside guests, inspect `systemd` unit states, simulate hard power loss, and verify network reachability across isolated virtual Ethernet VLANs.

### Multi-Node Flake Test Example

The following `flake.nix` defines a reproducible two-node integration test (`server` and `client`) connected on `virtualisation.vlans = [ 1 ]`. It validates that an NGINX reverse proxy starts cleanly, serves traffic over the internal VLAN, and survives a simulated hard crash.

```nix
{
  description = "Fleet configuration with sandboxed multi-node VM tests";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      checks.${system}.web-cluster = pkgs.testers.runNixOSTest {
        name = "web-cluster-integration";

        nodes = {
          server = { config, pkgs, ... }: {
            virtualisation.vlans = [ 1 ];
            networking.firewall.allowedTCPPorts = [ 80 ];

            services.nginx = {
              enable = true;
              virtualHosts."api.internal" = {
                locations."/healthz".return = "200 'ok\n'";
              };
            };
          };

          client = { config, pkgs, ... }: {
            virtualisation.vlans = [ 1 ];
            environment.systemPackages = [ pkgs.curl ];
          };
        };

        testScript = ''
          start_all()

          server.wait_for_unit("nginx.service")
          server.wait_for_open_port(80)

          client.wait_for_unit("network-online.target")
          response = client.succeed("curl -fsS -H 'Host: api.internal' http://server/healthz")
          assert response.strip() == "ok", f"Unexpected response: {response!r}"

          # Simulate abrupt power loss and verify clean recovery
          server.crash()
          server.start()
          server.wait_for_unit("nginx.service")
          server.wait_for_open_port(80)

          client.succeed("curl -fsS -H 'Host: api.internal' http://server/healthz")
        '';
      };
    };
}
```

Execute the test inside the Nix build sandbox:

```bash
nix flake check -L
```

> [!TIP]
> When a `testScript` assertion fails, rebuilding the entire derivation to tweak Python test logic wastes time. Build the interactive driver instead and attach a REPL to live VMs:
> ```bash
> nix build .#checks.x86_64-linux.web-cluster.driverInteractive
> ./result/bin/nixos-test-driver --interactive
> ```
> Inside the Python prompt, run `start_all()`, `server.shell_interact()`, or test new assertions before committing them to `flake.nix`.

## Binary Cache Pipelines and Artifact Signing

Evaluating and compiling OS closures on production nodes defeats the predictability of declarative deployments and exhausts CPU and RAM on edge devices. Production pipelines build closures in CI or dedicated builders, sign the resulting store paths, and push them to a binary cache.

Every Nix store path is signed with an Ed25519 keypair. The builder signs the NAR hash and references; target hosts verify that signature against `nix.settings.trusted-public-keys` before accepting a closure.

```bash
# Generate a signing keypair on a secure CI host or KMS-backed runner
nix key generate-secret --key-name fleet-cache-1 > /etc/nix/fleet-signing.sec
nix key convert-secret-to-public < /etc/nix/fleet-signing.sec > /etc/nix/fleet-signing.pub

# Sign a built system closure and push it to an S3 or Attic/Harmonia cache
CLOSURE=$(nix build .#nixosConfigurations.edge-01.config.system.build.toplevel --no-link --print-out-paths)
nix store sign --key-file /etc/nix/fleet-signing.sec --recursive "$CLOSURE"
nix copy --to "s3://my-nix-cache?region=us-east-1" "$CLOSURE"
```

On managed nodes, configure the cache endpoint and public key declaratively:

```nix
{
  nix.settings = {
    substituters = [
      "https://cache.nixos.org"
      "https://cache.internal.example.net"
    ];
    trusted-public-keys = [
      "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
      "fleet-cache-1:9xQv7mK2pL4rT8wZ1cN6vB3yH5jF0dG2sA4eR7uI8oP="
    ];
  };
}
```

## Fleet Deployment Architectures

Declarative fleet tools differ along two axes: **push versus pull** orchestration, and **automatic rollback** guarantees when a network-breaking configuration is activated.

| Tool | Model | Rollback Mechanism | Best Fit |
| :--- | :--- | :--- | :--- |
| `nixos-rebuild` | Push (SSH) | Manual `switch-to-configuration` or reboot | Small fleets, single-host debugging |
| `deploy-rs` | Push (SSH) | Magic rollback (auto-reverts if SSH confirmation fails) | Remote/cloud hosts where lockouts are costly |
| `colmena` | Push (SSH, parallel) | Tag-based staged rollouts; manual rollback | Medium-to-large homogeneous server fleets |
| `comin` | Pull (Git + cache) | Local generation rollback + Git revert | Edge devices behind NAT, air-gapped/intermittent links |

### Push Deployment with `deploy-rs` Magic Rollback

`deploy-rs` solves the classic remote-management hazard: pushing a firewall or interface change that severs SSH before the operator can revert it. When `deploy-rs` activates a new profile, it spawns a background watchdog on the target. If the deploying workstation cannot reconnect and remove the canary lock file within `confirmTimeout` (default 30 seconds), the target automatically re-activates the previous generation.

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
    deploy-rs.url = "github:serokell/deploy-rs";
  };

  outputs = { self, nixpkgs, deploy-rs }: {
    nixosConfigurations.gateway-01 = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [ ./hosts/gateway-01/configuration.nix ];
    };

    deploy.nodes.gateway-01 = {
      hostname = "10.20.0.10";
      profiles.system = {
        user = "root";
        sshUser = "deploy";
        magicRollback = true;
        autoRollback = true;
        confirmTimeout = 30;
        path = deploy-rs.lib.x86_64-linux.activate.nixos self.nixosConfigurations.gateway-01;
      };
    };
  };
}
```

Run a staged deployment and verify checks:

```bash
nix run github:serokell/deploy-rs -- .#gateway-01 --skip-checks
```

> [!WARNING]
> Magic rollback only protects against *runtime* activation failures (broken `nftables`, crashed `sshd`, misconfigured `systemd-networkd`). If a new kernel or `initramfs` fails to boot after a reboot, magic rollback cannot trigger because userspace never starts. Use `boot` testing or hardware watchdogs alongside `systemd-boot` boot counting for kernel upgrades.

### Parallel Tag-Based Rollouts with `colmena`

For fleets organized by role (`web`, `db`, `canary`), `colmena` evaluates all node configurations once in a single Nix invocation and deploys across tags concurrently:

```bash
# Deploy to canary nodes first, then roll out to production web nodes
colmena apply --on @canary
colmena apply --on @web --parallel 10
```

### Pull-Based Convergence for Edge Fleets

Devices behind carrier-grade NAT or intermittent cellular links cannot accept inbound SSH pushes. A pull-based agent such as `comin` or a hardened `systemd` timer polls a signed Git branch, fetches pre-built closures from the binary cache, and switches locally:

```nix
{
  services.comin = {
    enable = true;
    remotes = [{
      name = "origin";
      url = "https://git.internal.example.net/infra/nixos-fleet.git";
      branches.main.name = "main";
      poller.period = 300;
    }];
  };
}
```

## Activation Modes and Failure-Mode Analysis

Understanding how `switch-to-configuration` mutates a running host prevents partial states and boot-partition exhaustion.

| Command | Updates Bootloader | Activates Immediately | Persists Across Reboot |
| :--- | :--- | :--- | :--- |
| `nixos-rebuild test` | No | Yes | No |
| `nixos-rebuild boot` | Yes | No | Yes (next reboot) |
| `nixos-rebuild switch` | Yes | Yes | Yes |
| `nixos-rebuild dry-activate` | No | No (prints diff) | No |

### Common Production Failure Modes

1. **EFI System Partition (ESP) Exhaustion**: Every `nixos-rebuild switch` or `boot` copies the kernel and `initrd` into `/boot/EFI/nixos/`. On hosts with a 256 MiB or 512 MiB ESP, keeping dozens of generations fills the partition, causing `bootctl` or `systemd-boot` installation scripts to fail mid-switch. Pin `boot.loader.systemd-boot.configurationLimit = 10;` and run periodic garbage collection (`nix.gc.automatic = true`).
2. **Activation Script Failures Leaving Split State**: During `switch-to-configuration`, NixOS updates the system profile symlink first, then restarts changed `systemd` units. If a unit fails its `ExecStart` during activation, `nixos-rebuild` exits non-zero, **but the profile symlink and bootloader already point to the new generation**. Inspect the failed unit with `systemctl --failed` and `journalctl -xeu <unit>`, then either fix forward or explicitly run `/nix/var/nix/profiles/system-<prev>-link/bin/switch-to-configuration switch`.
3. **Closure Bloat from Unintended Build Inputs**: Referencing a compiler toolchain or `pkgs.hello` in an activation script pulls the entire dependency graph onto every edge node. Audit closure sizes in CI before pushing to caches:

```bash
# Inspect total closure size and top contributors
nix path-info -Sh .#nixosConfigurations.edge-01.config.system.build.toplevel
nix run nixpkgs#nix-tree -- .#nixosConfigurations.edge-01.config.system.build.toplevel
```

4. **Sandboxed Test vs. Hardware Divergence**: `runNixOSTest` boots with QEMU virtual devices (`virtio_blk`, `virtio_net`, `virtio_rng`) and no real TPM2 or physical NIC firmware. Always pair sandboxed `runNixOSTest` gates with a canary hardware boot using `nixos-rebuild boot` on a staging node before promoting a flake revision to the wider fleet.

## Related Chapters

- [Functional Store and Generations](01-functional-store-and-generations.md)
- [Flakes, Modules, and Custom OS Profiles](02-flakes-modules-and-custom-os-profiles.md)
- [Building Custom NixOS ISOs and Appliances](03-building-custom-nixos-isos-and-appliances.md)
