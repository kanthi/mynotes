---
title: Flake checks
---

# Flake checks

The `checks` output of a Nix flake is the standard entry point for automated verification. Running `nix flake check` evaluates every attribute under `checks.<system>.<name>`, builds the derivations for the host system, and fails non-zero if any build exits with an error. Because every check is a pure Nix derivation, `nix flake check` turns linting, unit tests, static analysis, and full multi-node NixOS VM integration tests into reproducible, cacheable build artifacts.

## How `nix flake check` works

`nix flake check` performs two distinct phases:

1. **Evaluation across all flake outputs**: Nix evaluates `packages`, `devShells`, `apps`, `overlays`, `nixosModules`, `nixosConfigurations` (top-level attributes), and `checks` to verify that every expression evaluates cleanly without syntax errors, missing attributes, or evaluation-time assertions.
2. **Realization of `checks.<current-system>.*`**: For the host system running the command, Nix builds every derivation in `checks.<system>` (unless `--no-build` is passed). Each check derivation must produce `$out`—even an empty directory or touch file—to succeed.

```nix
{
  outputs = { self, nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
    in
    {
      checks.${system} = {
        formatting = pkgs.runCommand "check-formatting" {
          nativeBuildInputs = [ pkgs.nixfmt-rfc-style ];
        } ''
          nixfmt --check ${self}
          touch $out
        '';
      };
    };
}
```

Every check runs inside the Nix build sandbox with no network access and a read-only copy of the flake source (`${self}`). If `nixfmt --check` exits non-zero, the build aborts before `touch $out` runs.

> [!NOTE]
> `nix flake check` only builds `checks.<system>` for the system architecture of the machine invoking it, unless you target a remote builder or run `--system`. However, it still **evaluates** attributes for all systems present in `checks` unless you use `--no-eval-cache` or structure your flake so evaluation is lazy.

## Fast static checks and `treefmt-nix`

Running a single `nixfmt` check scales poorly once a repository mixes Nix, Rust, Go, shell scripts, and Markdown. In 2025–2026 Nix repositories, `treefmt-nix` or `git-hooks.nix` consolidates formatters and linters into a single check derivation while exposing the exact same configuration as `formatter.<system>` for `nix fmt`.

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    treefmt-nix.url = "github:numtide/treefmt-nix";
    treefmt-nix.inputs.nixpkgs.follows = "nixpkgs";
  };

  outputs = { self, nixpkgs, treefmt-nix, ... }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      treefmtEval = treefmt-nix.lib.evalModule pkgs {
        projectRootFile = "flake.nix";
        programs = {
          nixfmt.enable = true;
          statix.enable = true;
          deadnix.enable = true;
          shellcheck.enable = true;
        };
      };
    in
    {
      formatter.${system} = treefmtEval.config.build.wrapper;

      checks.${system} = {
        formatting = treefmtEval.config.build.check self;
      };
    };
}
```

With this layout, developers run `nix fmt` locally to format everything, and CI runs `nix flake check` to verify that nothing unformatted or dead-code-laden was committed.

## NixOS VM integration tests (`runNixOSTest`)

Unit tests cannot verify systemd unit ordering, firewall rules, SELinux/AppArmor confinement, or database migrations against a real Linux kernel. `pkgs.testers.runNixOSTest` boots one or more headless QEMU virtual machines inside the Nix sandbox, runs a Python test driver against them, and fails the derivation if any assertion raises an exception.

```nix
{
  checks.x86_64-linux.web-smoke = pkgs.testers.runNixOSTest {
    name = "web-smoke";

    nodes.server = { config, pkgs, ... }: {
      services.nginx = {
        enable = true;
        virtualHosts."localhost" = {
          root = pkgs.runCommand "web-root" { } ''
            mkdir -p $out
            echo "ok" > $out/index.html
          '';
        };
      };
      networking.firewall.allowedTCPPorts = [ 80 ];
    };

    nodes.client = { pkgs, ... }: {
      environment.systemPackages = [ pkgs.curl ];
    };

    testScript = ''
      start_all()
      server.wait_for_unit("nginx.service")
      server.wait_for_open_port(80)

      out = client.succeed("curl -fsS http://server/")
      assert "ok" in out, f"unexpected response: {out}"
    '';
  };
}
```

The test driver connects the `server` and `client` VMs on an isolated virtual network (`eth1`), where hostnames resolve automatically. Because `runNixOSTest` is a standard derivation, you can also run it interactively during debugging without waiting for a full headless pass:

```bash
# Build the interactive driver instead of running the headless test
nix build .#checks.x86_64-linux.web-smoke.driverInteractive

# Launch QEMU with a Python REPL attached
./result/bin/nixos-test-driver --interactive
```

> [!TIP]
> Inside the interactive driver, run `start_all()` followed by `server.shell_interact()` to drop directly into a root shell on the guest VM.

## Checking `nixosConfigurations` directly

A common gap in flake setups is that `nix flake check` does not automatically build `nixosConfigurations.<host>.config.system.build.toplevel`. It only evaluates the top-level attribute set unless you explicitly wire each host's `toplevel` derivation into `checks`.

```nix
{
  checks.x86_64-linux = {
    host-prod-01 = self.nixosConfigurations.prod-01.config.system.build.toplevel;
  };
}
```

Wiring `toplevel` into `checks` guarantees that every NixOS host configuration in your repository builds cleanly on every pull request, before `nixos-rebuild` or `deploy-rs` ever touches a live machine.

## Structuring fast vs. slow checks in CI

Putting 20-minute QEMU VM tests and 3-second linters into `checks.<system>` works well when you have a shared binary cache, because unchanged derivations hit the cache immediately. Without a shared cache—or on resource-constrained CI runners—you can separate fast evaluation from heavy builds:

```bash
# Fast evaluation-only gate (catches syntax, type, and assertion errors)
nix flake check --no-build

# Build only lightweight lints and package unit tests
nix build .#checks.x86_64-linux.formatting --no-link

# Run a targeted VM test in a dedicated CI job
nix build -L .#checks.x86_64-linux.web-smoke
```

In GitHub Actions or Forgejo Actions, pair `nix flake check` with `DeterminateSystems/magic-nix-cache-action` or a self-hosted Attic/Harmonia cache so unchanged VM test closures are skipped rather than rebuilt on every commit.

## Common failure modes

- **Import From Derivation (IFD) inside checks**: Calling `builtins.readFile` on a derivation output inside `checks` forces Nix to build that derivation during `nix flake check --no-build` and breaks `--pure` evaluation pipelines that forbid IFD. Keep check logic inside `buildCommand` or `runCommand` scripts rather than reading build outputs back into Nix evaluation.
- **QEMU KVM unavailable in CI containers**: `runNixOSTest` requires `/dev/kvm` for reasonable performance. On unprivileged Docker runners without nested virtualization, QEMU falls back to TCG software emulation, which is 10–30x slower and frequently trips `wait_for_unit` timeouts. Provision runners with `/dev/kvm` exposed or increase timeouts explicitly via `virtualisation.qemu.options`.
- **Unscoped `${self}` invalidating every check**: Referencing `${self}` directly inside a check's shell script copies the entire repository into the Nix store on every commit, even if only `README.md` changed. Use `lib.fileset.toSource` to restrict each check's source tree to the files it actually inspects.
- **Darwin evaluation errors on Linux-only checks**: Putting a NixOS VM test under `checks.aarch64-darwin` causes `nix flake check` on macOS developers' machines to fail during evaluation or build. Guard Linux-only checks with `lib.optionalAttrs pkgs.stdenv.isLinux` so Darwin hosts only run checks they can execute.
- **OOM kills during parallel VM tests**: Each NixOS VM defaults to 1024 MiB of RAM. Running four multi-node VM tests concurrently on an 8 GiB CI runner will trigger the Linux OOM killer. Cap Nix build parallelism in CI with `--max-jobs 2` or tune `virtualisation.memorySize` per test node.

## Related chapters

- [Flake parts](07-flake-parts.md) for organizing `perSystem` `checks` alongside `packages` and `devShells`.
- [A Multi-Arch Flake Template that Stays Boring](11-multi-arch-flake-template.md) for filtering `checks` across Linux and Darwin systems.
- [Lock discipline](02-lock-discipline.md) for keeping check inputs reproducible across developer machines and CI.
