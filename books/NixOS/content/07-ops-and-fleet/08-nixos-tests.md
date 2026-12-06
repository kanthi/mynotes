---
title: nixosTest
---

# nixosTest

`nix flake check` verifying that `system.build.toplevel` evaluates and builds only proves that your Nix expressions type-check and packages compile. It does not prove that a `systemd` unit actually starts, that Nginx can reach an upstream socket, or that `nftables` permits traffic on the intended port. `pkgs.testers.runNixOSTest` closes that gap by booting one or more real NixOS virtual machines under QEMU/KVM and driving behavioral assertions from Python.

## How the NixOS Test Driver Works

When you build a `runNixOSTest` derivation, Nix constructs a complete Linux VM closure for every entry in `nodes` without needing disk images or installers:

- **Shared `/nix/store`**: Each VM mounts the host builder's `/nix/store` read-only over `9p`/`virtiofs`, so booting a VM takes seconds rather than gigabytes of disk copies.
- **Virtual Ethernet**: Nodes automatically join a private VDE switch (`eth1` on `192.168.1.0/24`) with `/etc/hosts` populated for every node name (`backend`, `proxy`, `client`).
- **Backdoor shell**: A `systemd` service inside each guest connects to a virtio serial console, allowing the Python `testScript` to execute arbitrary shell commands (`succeed`, `fail`, `wait_for_unit`, `wait_for_open_port`) as `root`.

## Multi-Node Integration Test in a Flake

The following flake defines a two-node test (`backend` running a Python HTTP server on port `8080`, `proxy` running Nginx in front of it) wired directly into `checks.x86_64-linux.web-proxy`:

```nix
# flake.nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";

  outputs = { self, nixpkgs, ... }:
  let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
  in
  {
    checks.${system}.web-proxy = pkgs.testers.runNixOSTest {
      name = "web-proxy-integration";

      nodes = {
        backend = { pkgs, ... }: {
          networking.firewall.allowedTCPPorts = [ 8080 ];

          systemd.services.demo-api = {
            wantedBy = [ "multi-user.target" ];
            after = [ "network.target" ];
            serviceConfig = {
              ExecStart = "${pkgs.python3}/bin/python3 -m http.server 8080";
              DynamicUser = true;
            };
          };
        };

        proxy = { ... }: {
          networking.firewall.allowedTCPPorts = [ 80 ];

          services.nginx = {
            enable = true;
            virtualHosts."localhost".locations."/" = {
              proxyPass = "http://backend:8080";
            };
          };
        };
      };

      testScript = ''
        start_all()

        backend.wait_for_unit("demo-api.service")
        backend.wait_for_open_port(8080)

        proxy.wait_for_unit("nginx.service")
        proxy.wait_for_open_port(80)

        with subtest("Proxy forwards HTTP traffic to backend"):
            output = proxy.succeed("curl -fsS http://localhost/")
            assert "Directory listing" in output, f"Unexpected response: {output}"

        with subtest("Firewall blocks closed ports on backend"):
            proxy.fail("curl -fsS --max-time 2 http://backend:9090/")
      '';
    };
  };
}
```

Run the test suite with:

```bash
nix flake check -L
```

Because `runNixOSTest` is a standard Nix derivation, passing runs are cached in `/nix/store` and your binary cache—subsequent `nix flake check` invocations skip re-running unchanged tests.

## Interactive Debugging

When a `testScript` assertion fails, reading build logs alone can be slow. Every `runNixOSTest` derivation exposes a `.driverInteractive` attribute that launches the VMs and drops you into a Python REPL:

```bash
nix build .#checks.x86_64-linux.web-proxy.driverInteractive
./result/bin/nixos-test-driver
```

Inside the REPL, you can boot the nodes, step through commands, or open an interactive root shell inside any guest VM:

```python
>>> start_all()
>>> backend.wait_for_unit("demo-api.service")
>>> proxy.shell_interact()
```

> [!TIP]
> You can also test your real host modules inside `nodes` by importing `./modules/nixos/my-service.nix` directly, overriding only hardware-specific settings (such as `boot.loader`) if you import a full host file.

## Failure Modes

### Missing `/dev/kvm` in CI Runners

Without hardware virtualization (`/dev/kvm`), QEMU falls back to software TCG emulation, which slows VM boot by 10x and frequently causes `wait_for_unit` timeouts.

**Mitigation**: Expose `/dev/kvm` to your CI runner containers, or increase `virtualisation.cores` / service timeouts only where KVM is unavailable.

### Flaky Tests from `time.sleep()`

Using `time.sleep(5)` in `testScript` introduces race conditions under load: the test either fails intermittently when a VM boots slowly or wastes CI time sleeping longer than necessary.

**Mitigation**: Always synchronize on readiness primitives: `wait_for_unit("...")`, `wait_for_open_port(port)`, `wait_for_file("/run/...")`, or `wait_until_succeeds("...")`.

### Network Access Inside the Sandbox

Nix builds—including `runNixOSTest`—execute inside a network-isolated sandbox. Any `testScript` or service that attempts to reach `1.1.1.1`, `github.com`, or an external package registry fails deterministically.

**Mitigation**: Mock external dependencies as additional nodes in `nodes` (for example, a local `nginx` or `bind` node) or pass pre-fetched fixed-output derivations into the VM configuration.

## Test both module modes and observable behavior

A module test should verify more than that a service starts. Exercise both managed configuration and compatibility with an existing user-supplied configuration, then assert the externally observable result from a test VM. This catches regressions in option selection, generated files, systemd behavior, and service reachability. If the service logs to both stdout and a private file, decide which source is authoritative so logs are not duplicated or lost during collection.
