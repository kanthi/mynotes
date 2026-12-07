---
title: Testing in CI Pipelines
---

# Testing in CI Pipelines

Continuous integration for Nix and NixOS configurations operates across three distinct verification layers: pure evaluation and static analysis, derivation builds, and full-system integration tests inside virtual machines. Because Nix derivations are content-addressed and sandboxed, a CI pipeline can schedule these layers as a directed acyclic graph, failing fast on syntax or type errors before allocating KVM runners for multi-minute VM boots.

## The Three-Tier Verification Pyramid

A `flake.nix` exposes standardized outputs under `checks.<system>`, `packages.<system>`, and `nixosConfigurations.<name>`. Structuring CI around these outputs separates cheap checks from expensive compute:

| Tier | Scope | Typical Runtime | Compute Needs | Command |
| :--- | :--- | :--- | :--- | :--- |
| 1. Static & Eval | Formatting, lints, flake evaluation | 5–30 seconds | Low RAM, no KVM | `nix flake check --no-build` |
| 2. Build | Packages, devShells, `toplevel` closures | 1–10 minutes | Medium RAM, binary cache | `nix build .#nixosConfigurations.web.config.system.build.toplevel` |
| 3. Integration | Multi-node `nixosTest` VMs | 2–15 minutes | KVM (`/dev/kvm`), high RAM | `nix build .#checks.x86_64-linux.web-test` |

Running `nix flake check` monolithically evaluates and builds every check, package, and devShell for the current system in a single process. On large monorepos or 7 GB hosted CI runners, monolithic evaluation frequently triggers the Linux OOM killer before a single build starts. Splitting evaluation from execution prevents this failure mode.

## Tier 1: Fast Evaluation and Static Analysis

Static checks validate Nix expressions without realizing build outputs. Using `nixfmt` (RFC 166 style), `statix` (anti-pattern linter), and `deadnix` (unused binding detector) catches common mistakes in seconds:

```nix
# flake.nix (excerpt)
{
  outputs = { self, nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      checks.${system} = {
        formatting = pkgs.runCommand "check-formatting" {
          nativeBuildInputs = [ pkgs.nixfmt-rfc-style ];
        } ''
          nixfmt --check ${self}
          touch $out
        '';

        lint = pkgs.runCommand "check-lint" {
          nativeBuildInputs = [ pkgs.statix pkgs.deadnix ];
        } ''
          statix check ${self}
          deadnix --fail ${self}
          touch $out
        '';
      };
    };
}
```

Because `${self}` copies the tracked flake source into the Nix store, `runCommand` executes hermetic, cacheable checks. If the source tree has not changed, Nix substitutes the empty `$out` marker from the binary cache in milliseconds.

### Parallel Evaluation with `nix-eval-jobs`

Single-threaded `nix flake check` evaluates every attribute sequentially in one heap. In production pipelines, `nix-eval-jobs` spawns isolated worker processes per attribute and emits newline-delimited JSON containing the `.drvPath` and cache status for each job:

```bash
nix-eval-jobs \
  --flake .#checks.x86_64-linux \
  --gc-roots-dir ./gc-roots \
  --workers 4 \
  --max-memory-size 2048 \
  --check-cache-status
```

Each worker enforces `--max-memory-size` (in MiB), preventing a runaway evaluation from crashing the runner. Downstream CI steps or tools such as `nix-fast-build` consume this stream, skip derivations already present in the binary cache (`isCached: true`), and build only uncached targets.

## Tier 2: Building System Closures Without Deploying

Before running VM tests or deploying to hosts, verify that every `nixosConfigurations` entry evaluates and builds its `toplevel` closure:

```nix
# Expose every NixOS host closure as a flake check
checks.x86_64-linux = {
  host-edge = self.nixosConfigurations.edge.config.system.build.toplevel;
  host-db   = self.nixosConfigurations.db.config.system.build.toplevel;
};
```

Building `config.system.build.toplevel` compiles the kernel, initrd, systemd units, `/etc` templates, and all referenced packages, proving that no module options conflict and no upstream package build is broken. It does not require root privileges or KVM.

## Tier 3: Integration Testing with `runNixOSTest`

NixOS ships `pkgs.testers.runNixOSTest`, which boots one or more declarative NixOS VMs under QEMU and drives them from a Python test script. Every node shares the host's `/nix/store` read-only via Virtio-FS or 9p, so VM disk images stay small and boot in seconds.

```nix
# tests/nginx-tls.nix
{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "nginx-reverse-proxy";

  nodes = {
    server = { config, pkgs, ... }: {
      services.nginx = {
        enable = true;
        virtualHosts."app.internal" = {
          locations."/healthz".return = "200 'ok\n'";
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

    out = client.succeed("curl -fsS http://server/healthz")
    assert out.strip() == "ok", f"Unexpected response: {out}"
  '';
}
```

### Optimizing Test Iteration and Caching

`runNixOSTest` separates the VM setup from the Python test script, but changing `testScript` still triggers a re-run of the test derivation. To iterate locally or debug a failing CI run without rebuilding the VM closures, build the `.driver` attribute:

```bash
# Build the interactive test driver without running testScript
nix build .#checks.x86_64-linux.nginx-reverse-proxy.driver

# Run the test script interactively or step through Python
./result/bin/nixos-test-driver --interactive
```

Inside the interactive prompt, `start_all()`, `server.shell_interact()`, and `test_script()` allow inspecting systemd journals and network namespaces live.

## CI Pipeline Implementation

### GitHub Actions with `nix-fast-build`

Modern GitHub Actions workflows for NixOS use `DeterminateSystems/nix-installer-action` (or `cachix/install-nix-action`) paired with `magic-nix-cache-action` or a self-hosted cache. Standard `ubuntu-24.04` GitHub-hosted runners expose `/dev/kvm` with appropriate permissions, enabling hardware-accelerated `nixosTest` execution out of the box.

```yaml
# .github/workflows/ci.yml
name: NixOS CI
on:
  pull_request:
  push:
    branches: [main]

jobs:
  verify:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4

      - name: Install Nix
        uses: DeterminateSystems/nix-installer-action@main

      - name: Configure Binary Cache
        uses: cachix/cachix-action@v15
        with:
          name: my-org-cache
          authToken: ${{ secrets.CACHIX_AUTH_TOKEN }}

      - name: Verify KVM availability
        run: |
          if [ ! -e /dev/kvm ]; then
            echo "::warning::/dev/kvm missing; VM tests will fall back to TCG emulation"
          fi

      - name: Evaluate and build all checks
        run: |
          nix run nixpkgs#nix-fast-build -- \
            --flake .#checks.x86_64-linux \
            --no-nom \
            --skip-cached
```

> [!TIP]
> On pull requests from external forks, `secrets.CACHIX_AUTH_TOKEN` is unavailable. Omit `authToken` on untrusted PRs so `cachix-action` operates in read-only mode, pulling cached dependencies without granting write access to the binary cache.

### GitLab CI with Matrix Split

On GitLab CI, self-hosted runners often lack `/dev/kvm` on general-purpose pods while dedicating bare-metal or nested-virt runners tagged `kvm` to integration tests:

```yaml
# .gitlab-ci.yml
stages:
  - eval
  - build
  - test

eval-lint:
  stage: eval
  image: nixos/nix:2.24.11
  script:
    - nix --extra-experimental-features "nix-command flakes" flake check --no-build
    - nix --extra-experimental-features "nix-command flakes" build .#checks.x86_64-linux.formatting .#checks.x86_64-linux.lint

build-hosts:
  stage: build
  image: nixos/nix:2.24.11
  script:
    - nix --extra-experimental-features "nix-command flakes" build .#checks.x86_64-linux.host-edge

vm-integration:
  stage: test
  tags:
    - kvm
  image: nixos/nix:2.24.11
  script:
    - nix --extra-experimental-features "nix-command flakes" build .#checks.x86_64-linux.nginx-reverse-proxy
```

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| Missing KVM acceleration | VM test times out after 10–30 minutes during kernel boot | Runner lacks `/dev/kvm` or `kvm` group permissions; QEMU falls back to software TCG | Route VM jobs to `ubuntu-24.04` or `kvm`-tagged runners; verify `ls -l /dev/kvm` in preflight |
| Runner OOM during eval | `nix flake check` killed with exit code 137 | Monolithic evaluation of multiple `nixpkgs` instances exceeds 7 GB RAM | Replace `nix flake check` with `nix-eval-jobs --max-memory-size 2048` or `nix-fast-build` |
| Sandbox network failure | `curl` or `fetchFromGitHub` fails inside `testScript` or check | Nix build sandbox disables external networking except for fixed-output derivations | Pre-fetch fixtures as Nix derivations or mock external endpoints inside a second test node |
| Flaky service startup | `client.succeed(...)` fails intermittently with connection refused | Test proceeds after `wait_for_unit` before the daemon binds its socket | Always pair `wait_for_unit` with `wait_for_open_port` or `wait_until_succeeds` |
| Cross-arch eval mismatch | `nix flake check` fails evaluating `aarch64-linux` on `x86_64-linux` | `checks` contains derivations for systems the runner cannot build | Pass `--system x86_64-linux` or target `.#checks.x86_64-linux` explicitly |

For a complete production example wiring an API node, NATS JetStream, PostgreSQL, WireGuard, TLS PKI, and crash-failover assertions into CI, see [Automated Multi-Node NixOS VM Integration Test Harness](09-multi-node-vm-integration-harness.md). For environments where `/dev/kvm` is permanently unavailable, see [systemd-nspawn Test Backend](08-systemd-nspawn-test-backend.md) for container-based system testing, and [Build Caching Strategies](04-build-caching-strategies.md) for avoiding redundant rebuilds across pipeline stages.

## Trace the NixOS build and release chain

A NixOS release depends on more than a single CI job: source changes are evaluated and built, artifacts are signed or otherwise authenticated, and images are distributed through storage and mirrors. For an organization consuming those outputs, verify trusted substituters and signing keys, pin the nixpkgs revision, and distinguish upstream release artifacts from locally produced images. This model helps explain why a green package build and a trustworthy deployed system are related but separate claims. For a useful overview of the project infrastructure, see [how NixOS is built](https://blog.erethon.com/blog/2025/07/31/how-nixos-is-built/).
