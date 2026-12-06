---
title: nixosTest mastery
---

# nixosTest mastery

`nixosTest` (`pkgs.testers.runNixOSTest`) spins up one or more ephemeral QEMU/KVM NixOS virtual machines, boots them with real `systemd`, real kernel networking, and a read-only `/nix/store` shared from the host over 9p/virtiofs, and drives them from a Python test script. Because it runs the actual NixOS module system and systemd units rather than mocks, it is the primary integration test tool for NixOS services, firewalls, boot stages, and multi-node topologies.

## Test runner architecture

When you build a `runNixOSTest` derivation, Nix:

1. Evaluates each declared node (`nodes.server`, `nodes.client`, etc.) as a stripped-down NixOS system tailored for QEMU.
2. Generates a Python driver script containing a `Machine` object per node, backed by a QEMU monitor socket, serial console, and a `backdoor` systemd service inside the guest.
3. Connects all nodes to one or more virtual VDE Ethernet switches (`vlans`) so `server` and `client` resolve each other by hostname and exchange real TCP/UDP traffic.
4. Executes `testScript` inside the sandbox (no external internet access), failing the derivation build if any assertion raises or a command returns non-zero.

## Multi-node integration test example

The following runnable flake defines a two-node test (`server` running `nginx` behind the NixOS firewall, `client` verifying HTTP responses and TLS/header behavior) and exposes it under `checks.x86_64-linux.web-integration`.

```nix
# flake.nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

  outputs = { nixpkgs, ... }: let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
  in {
    checks.${system}.web-integration = pkgs.testers.runNixOSTest {
      name = "web-integration";

      # Share the already-evaluated pkgs across all nodes to avoid double eval
      node.pkgs = pkgs;

      nodes = {
        server = { ... }: {
          services.nginx = {
            enable = true;
            virtualHosts."server" = {
              locations."/health".return = "200 'ok\n'";
            };
          };
          networking.firewall.allowedTCPPorts = [ 80 ];
        };

        client = { pkgs, ... }: {
          environment.systemPackages = [ pkgs.curl ];
        };
      };

      testScript = ''
        start_all()

        server.wait_for_unit("nginx.service")
        server.wait_for_open_port(80)

        with subtest("client reaches server health endpoint"):
            out = client.succeed("curl -fsS http://server/health")
            assert out.strip() == "ok", f"unexpected body: {out!r}"

        with subtest("service survives abrupt reboot"):
            server.crash()
            server.start()
            server.wait_for_unit("nginx.service")
            server.wait_for_open_port(80)
            client.succeed("curl -fsS http://server/health")
      '';
    };
  };
}
```

Run the test headlessly:

```bash
nix build -L .#checks.x86_64-linux.web-integration
```

### Essential Python driver primitives

| Method | Behavior | When to use |
| :--- | :--- | :--- |
| `start_all()` | Boots all declared VMs concurrently | First line of almost every `testScript` |
| `node.wait_for_unit("foo.service")` | Blocks until systemd reports `active (running)` | Waiting for daemons before sending traffic |
| `node.wait_for_open_port(5432)` | Polls localhost TCP socket until listening | Ensuring a daemon is accepting connections, not just started |
| `node.wait_until_succeeds(cmd)` | Retries shell command until exit code 0 | Waiting for eventual consistency, DB readiness, or DNS |
| `node.succeed(cmd)` / `fail(cmd)` | Runs command via backdoor shell; asserts exit 0 / non-0 | Verifying client requests, CLI output, or firewall blocks |
| `node.crash()` / `shutdown()` / `start()` | Simulates power loss or clean ACPI shutdown, then boots | Testing state persistence, filesystem recovery, and boot units |
| `subtest("label")` | Groups assertions in structured test logs | Separating setup, happy path, and failure-injection phases |

## Interactive debugging

Debugging a failing `nixosTest` by editing `testScript` and re-running `nix build` wastes minutes per iteration. Instead, build the `.driverInteractive` attribute and drop into the Python REPL:

```bash
nix build .#checks.x86_64-linux.web-integration.driverInteractive
./result/bin/nixos-test-driver --interactive
```

Inside the interactive prompt:

```python
>>> start_all()
>>> server.wait_for_unit("nginx.service")
>>> server.succeed("systemctl status nginx")
>>> server.shell_interact()   # Drops you into an interactive root shell inside the VM
>>> test_script()             # Re-runs the full testScript against live or fresh VMs
```

If you need to inspect logs after a headless failure without entering interactive mode, pass `-L` to `nix build` or inspect `journalctl` inside the `testScript` on exception:

```python
try:
    server.wait_for_unit("my-app.service", timeout=30)
except Exception:
    print(server.succeed("journalctl -u my-app.service --no-pager -n 100"))
    raise
```

## Performance and CI reliability

### Sharing `pkgs` and avoiding extra evaluations

By default, each node in `nodes` evaluates `nixpkgs` with its own `nixpkgs.config` and `overlays`. For a 3-node test, that triples evaluation memory and time. Setting `node.pkgs = pkgs;` (or `node.pkgsReadOnly = true;` when nodes do not need custom `nixpkgs.config` overrides) cuts evaluation time dramatically.

### Sizing VM memory and cores

The default VM memory (`1024` MiB) is tight for JVM, Rust, or database-heavy services, causing silent OOM kills inside the guest. Increase it per node when needed:

```nix
nodes.db = { ... }: {
  virtualisation = {
    memorySize = 2048;
    cores = 2;
  };
};
```

### Testing `nixos-rebuild` or mutable `/nix/store`

Because the host `/nix/store` is mounted read-only inside the VM, commands that write to `/nix/store` (such as `nix build` or `nixos-rebuild switch` inside the guest) fail unless you enable an overlay:

```nix
nodes.target = { ... }: {
  virtualisation.writableStore = true;
};
```

> [!WARNING]
> Running `nixosTest` on CI runners without `/dev/kvm` falls back to software emulation (QEMU TCG), which is 10x–30x slower and frequently hits default systemd and `wait_for_unit` timeouts. Enable nested virtualization or route `nixos-test` derivations to KVM-capable builders via `requiredSystemFeatures = [ "kvm" ]`.

## Failure-mode analysis

| Symptom | Root cause | Fix |
| :--- | :--- | :--- |
| Intermittent connection refused in `client.succeed` | Used `time.sleep(2)` instead of readiness polling, or checked `wait_for_unit` for a non-`notify` service | Always pair `wait_for_unit` with `wait_for_open_port` or `wait_until_succeeds` |
| `Machine` killed mid-test with no clear error | Guest kernel OOM killer terminated the service under default 1024 MiB RAM | Increase `virtualisation.memorySize`; check `dmesg` in failure handler |
| `Read-only file system` when modifying `/nix/store` in guest | Guest `/nix/store` is a read-only virtiofs/9p mount | Set `virtualisation.writableStore = true` on that node |
| Test passes locally, times out in CI | CI runner lacks `/dev/kvm` and fell back to TCG | Ensure KVM is exposed to the Nix build sandbox or require `kvm` system feature |
| Evaluation OOMs on multi-node test | Every node re-evaluates `nixpkgs` independently | Set `node.pkgs = pkgs;` at the top level of `runNixOSTest` |

## Debugging the NixOS test driver

A NixOS integration test is a derivation that starts one or more VMs and runs a Python test script through the driver. When a test fails, inspect the generated test logs and VM serial output, then reproduce the relevant node behavior in an interactive VM if needed. Avoid asserting only that a unit is active: wait for the service's actual port or application response, and test the negative path that should be rejected. The NixOS wiki and [integration-test driver walkthrough](https://nixcademy.com/posts/nixos-integration-tests/) provide setup and debugging context.

## Test a package across operating-system images

The NixOS VM driver is a strong fit for testing NixOS configuration, but a package may also need to work on other Linux distributions. Frameworks such as `nix-vm-test` use virtual machines to exercise installation and runtime behavior across several OS images, and can expose an interactive driver for debugging. Check whether the project and its current version support the target distributions and networking model before adopting it; this is a different test boundary from a NixOS module test. Reference: [nix-vm-test](https://numtide.com/blog/nix-vm-test-reproducible-integration-tests/).
