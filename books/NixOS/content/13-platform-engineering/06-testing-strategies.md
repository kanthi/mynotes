---
title: Testing Strategies for Nix Configurations
---

# Testing Strategies for Nix Configurations

Because NixOS configurations are declarative functions from inputs to bootable systems, regressions can be caught deterministically before any packet reaches production. A complete testing strategy layers fast evaluation checks, pure Nix unit tests, and full multi-node QEMU integration tests (`testers.runNixOSTest`) into CI.

## The Nix Testing Pyramid

Each testing tier trades execution speed for runtime fidelity:

| Tier | Mechanism | Typical Runtime | What It Catches |
| :--- | :--- | :--- | :--- |
| Static & Eval | `nix-eval-jobs`, `statix`, `deadnix` | Seconds | Syntax errors, dead bindings, module option type mismatches, broken `assertions` |
| Pure Unit Tests | `lib.debug.runTests` | Sub-second | Custom helper functions, overlay logic, port/IP calculation helpers |
| Package Checks | `doCheck = true`, `checks.<sys>` | Seconds–Minutes | Application unit tests, linters, reproducible build regressions |
| VM Integration | `testers.runNixOSTest` | 1–5 Minutes | Systemd unit startup, firewall rules, TLS handshakes, multi-node clustering |

## Static Analysis and Fleet-Wide Evaluation

Before booting a single VM, verify that every host in `nixosConfigurations` evaluates cleanly and satisfies all NixOS `assertions`. Evaluating `system.build.toplevel.drvPath` forces the module system to resolve every option and check every assertion without compiling packages:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Evaluate every NixOS host configuration in parallel
nix-eval-jobs --flake .#nixosConfigurations --workers 4 \
  | jq -e 'select(.error != null) | error(.error)'
```

Pair evaluation checks with formatting and static linting in `checks.<system>`:

```nix
# nix/dev/checks.nix
{ ... }:
{
  perSystem = { pkgs, self', ... }: {
    checks = {
      formatting = pkgs.runCommand "check-nixfmt" {
        nativeBuildInputs = [ pkgs.nixfmt-rfc-style ];
      } ''
        nixfmt --check ${../..}
        touch $out
      '';

      statix = pkgs.runCommand "check-statix" {
        nativeBuildInputs = [ pkgs.statix ];
      } ''
        statix check ${../..}
        touch $out
      '';
    };
  };
}
```

### Pure Nix Unit Tests

For custom library functions (for example, CIDR allocators or module helpers), use `lib.debug.runTests` inside a `runCommand` check:

```nix
# lib/tests.nix
{ pkgs }:
let
  lib = pkgs.lib;
  myLib = import ./default.nix { inherit lib; };

  results = lib.debug.runTests {
    testPortOffset = {
      expr = myLib.servicePort 8000 3;
      expected = 8003;
    };
  };
in
pkgs.runCommand "lib-unit-tests" { } ''
  ${if results == [] then "touch $out" else ''
    echo "Failed tests: ${builtins.toJSON results}"
    exit 1
  ''}
''
```

`lib.debug.runTests` returns an empty list `[]` when all assertions pass, or a list of `{ name, expected, result }` records on failure.

## Multi-Node VM Integration Tests

`pkgs.testers.runNixOSTest` boots one or more complete NixOS virtual machines inside the Nix sandbox over an isolated virtual Ethernet network (`vlans`), orchestrated by a Python test driver.

```nix
# tests/auth-proxy.nix
{ pkgs, self }:

pkgs.testers.runNixOSTest {
  name = "auth-proxy-integration";

  nodes = {
    backend = { ... }: {
      imports = [ self.nixosModules.auth-api ];
      services.auth-api = {
        enable = true;
        port = 8080;
      };
      networking.firewall.allowedTCPPorts = [ 8080 ];
    };

    proxy = { ... }: {
      services.nginx = {
        enable = true;
        virtualHosts."auth.internal" = {
          locations."/" = {
            proxyPass = "http://backend:8080";
          };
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

    backend.wait_for_unit("auth-api.service")
    backend.wait_for_open_port(8080)

    proxy.wait_for_unit("nginx.service")
    proxy.wait_for_open_port(80)

    with subtest("Client reaches backend through nginx proxy"):
        out = client.succeed("curl -sf http://proxy/healthz")
        assert "ok" in out, f"Unexpected healthz body: {out}"

    with subtest("Firewall blocks direct unexposed port"):
        client.fail("curl -sf --connect-timeout 2 http://backend:9090/metrics")
  '';
}
```

### Interactive Test Debugging

When a VM test fails in CI or locally, guessing at timeouts slows down iteration. Build the `.driverInteractive` attribute and step through the Python `testScript` interactively:

```bash
# Build and launch the interactive QEMU test runner
nix run .#checks.x86_64-linux.auth-proxy-integration.driverInteractive
```

Inside the Python REPL:

```python
>>> start_all()
>>> backend.wait_for_unit("auth-api.service")
>>> backend.shell_interact()   # Drops directly into a root shell inside the backend VM
```

> [!TIP]
> Set `interactive.nodes.backend.virtualisation.memorySize = 2048;` or use `test_script()` to run the full script and pause on failure so you can inspect `journalctl` inside the live VM.

## Running NixOS Tests in CI

VM tests require `/dev/kvm` for near-native speed. In CI environments without nested virtualization, QEMU falls back to TCG software emulation, which is 10–20x slower and can trigger default systemd unit timeouts.

To keep CI reliable across both KVM and non-KVM runners:

1. **Require `kvm` feature tags** on builders that run VM tests (`supported-features = [ "kvm" "nixos-test" ]`) so Nix schedules them onto bare-metal or nested-virt runners.
2. **Disable graphical overhead** inside test nodes (`virtualisation.graphics = false;` is the default in modern `runNixOSTest`, but verify custom desktop modules do not enable X11/Wayland unless testing a GUI).
3. **Orchestrate parallel test runs with `nix-fast-build`**:

```bash
nix-fast-build \
  --flake .#checks.x86_64-linux \
  --no-nom \
  --skip-cached
```

`nix-fast-build` combines `nix-eval-jobs` with parallel `nix build` execution, caching, and clean per-check failure reporting.

## Common Failure Modes

- **Forgetting firewall rules in `nodes`**: NixOS enables `networking.firewall.enable = true` by default inside test VMs just as on production hosts. Multi-node tests frequently hang on `wait_until_succeeds("curl ...")` until `networking.firewall.allowedTCPPorts` is opened on the target node.
- **External network assumptions**: The Nix build sandbox has no internet access (`lo` and virtual `vlans` only). Any service in a VM test that attempts to query public DNS, pull container images, or reach `acme` Let's Encrypt endpoints will fail. Mock external dependencies with a local test node (for example, `pebble` for ACME or a local `nginx` static file server).
- **Fixed `time.sleep()` in `testScript`**: Sleeping for arbitrary durations causes flaky failures under load. Always replace `time.sleep` with `node.wait_for_unit(...)`, `node.wait_for_open_port(...)`, or `node.wait_until_succeeds(...)`.

## VM integration tests for system behavior

NixOS VM tests let a test define several virtual machines, boot complete configurations under QEMU, and drive them with Python assertions. This is useful when correctness depends on service readiness, DNS resolution between nodes, firewall behavior, or interactions among system modules; unit tests of a derivation cannot cover those runtime contracts. Wait for units or ports before assertions, test failure cases as well as the happy path, and keep the test topology small enough to run in CI. Hosted runners may need KVM access; verify runner capabilities and resource limits before relying on nested virtualization. References: [NixOS VM tests](https://bmcgee.ie/posts/2025/02/nixos-the-power-of-vm-tests/) and [running NixOS VMs in GitHub Actions](https://jnsgr.uk/2024/02/nixos-vms-in-github-actions/).
