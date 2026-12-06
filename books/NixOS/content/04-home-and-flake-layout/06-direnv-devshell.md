---
title: direnv and project shells
---

# direnv and project shells

Installing compilers, language runtimes, and project-specific CLIs into `home.packages` or `environment.systemPackages` creates global version conflicts and bloats the system closure. Project toolchains belong in per-repository `devShells` outputs, activated automatically on directory entry via `direnv` and `nix-direnv`.

## How `direnv` and `nix-direnv` Work Together

Plain `direnv` evaluates `.envrc` on every prompt or directory change. Calling `nix develop` directly inside `.envrc` would re-evaluate the flake and rebuild the environment repeatedly. `nix-direnv` solves this by:

1. Evaluating the flake `devShell` once and caching the resulting environment variables in `.direnv/`.
2. Registering a garbage-collector root symlink in `.direnv/flake-profile-*` so the shell's store paths are protected from `nix-collect-garbage` while the project exists.
3. Watching `flake.nix` and `flake.lock` (plus any files registered via `watch_file`) and re-evaluating only when those inputs change.

## Configuring Home Manager and Nix GC Retention

Enable `direnv` and `nix-direnv` in Home Manager, and configure Nix to retain build-time outputs and derivations so `nix-collect-garbage` does not delete cached `devShell` dependencies:

```nix
# homes/alice/direnv.nix
{ ... }:
{
  programs.direnv = {
    enable = true;
    enableZshIntegration = true;
    nix-direnv.enable = true;
  };
}
```

In your NixOS host configuration (`modules/common/nix.nix`), enable `keep-outputs` and `keep-derivations`:

```nix
{ ... }:
{
  nix.settings = {
    keep-outputs = true;
    keep-derivations = true;
  };
}
```

> [!IMPORTANT]
> Without `keep-outputs = true` and `keep-derivations = true`, running `nix-collect-garbage` deletes `.drv` files and build-only inputs referenced by your `devShell`. The next `cd` into the repository will then re-download or rebuild the shell from scratch.

## Defining a Project `devShell`

A minimal project `flake.nix` exposes `devShells.<system>.default` using `pkgs.mkShell`:

```nix
# flake.nix
{
  description = "API service development environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
  };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system:
        f (import nixpkgs { inherit system; })
      );
    in
    {
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            go
            gopls
            golangci-lint
            sqlc
            jq
          ];

          env = {
            CGO_ENABLED = "0";
          };

          shellHook = ''
            # Keep shellHook silent or guard interactive output
            if [ -t 1 ]; then
              echo "Loaded devShell: $(go version)"
            fi
          '';
        };
      });
    };
}
```

Prefer the `env = { ... };` attribute set in `pkgs.mkShell` over raw `export` statements in `shellHook`. Variables in `env` are captured cleanly by `nix-direnv` and exported to editors without executing arbitrary shell code.

## Writing `.envrc` and Security Approval

Create `.envrc` at the repository root:

```bash
use flake
watch_file nix/shell.nix
dotenv_if_exists .env.local
```

Commit `.envrc`, `flake.nix`, and `flake.lock` to Git, and add `.direnv/` to `.gitignore`:

```text
# .gitignore
.direnv/
.env.local
```

Because `.envrc` executes arbitrary shell code, `direnv` blocks unapproved files by default. Inspect `.envrc` and `flake.nix`, then approve the directory once:

```bash
direnv allow
```

Any subsequent edit to `.envrc` invalidates its content hash and requires another `direnv allow`. Edits to `flake.nix` or `flake.lock` trigger a cached reload automatically without re-running `direnv allow`.

> [!WARNING]
> Never commit `.envrc` files that pull untrusted remote flakes without pinned `flake.lock` revisions, and never add `direnv allow` to a `shellHook`.

## Multiple Shells and Editor Integration

A flake can expose named shells alongside `default` (for example, `devShells.x86_64-linux.ci` or `devShells.x86_64-linux.docs`). Select a named shell in `.envrc` with:

```bash
use flake .#docs
```

Editors launched from an activated terminal inherit the `devShell` `PATH` automatically. When launching an editor from a desktop launcher (outside a terminal), use an editor integration so LSP servers resolve the project's `devShell`:

- **VS Code**: install `mkhl.direnv`, which reloads the extension host environment from `direnv export json`.
- **Neovim**: use `direnv.vim` or `direnv-nvim` so `:LspRestart` picks up project-local `gopls`, `rust-analyzer`, or `nil`.
- **Helix**: launch `hx .` from the project terminal, or wrap launch via `direnv exec . hx .`.

## Common Failure Modes

| Symptom | Root Cause | Resolution |
|---|---|---|
| `error: path '.../flake.nix' does not exist` | Flakes ignore untracked files in a Git repository | Stage new Nix files with `git add flake.nix flake.lock` |
| Editor LSP or `ssh` breaks with protocol parse error | `shellHook` prints unconditionally to stdout, corrupting JSON-RPC or `direnv export` | Guard output with `[ -t 1 ]` or write informational messages to stderr (`>&2`) |
| `devShell` re-evaluates slowly on every `cd` | `nix-direnv` is not enabled, or `keep-outputs` is false and GC ran | Enable `programs.direnv.nix-direnv.enable = true` and `nix.settings.keep-outputs = true` |
| Stale `.direnv` cache after editing an imported `.nix` file | `nix-direnv` only watches `flake.nix` and `flake.lock` by default | Add `watch_file path/to/file.nix` to `.envrc` or run `direnv reload` |
| `direnv` reports `use flake` is unknown | `nix-direnv` script is not sourced in `direnvrc` | Verify Home Manager generated `~/.config/direnv/direnvrc` (`cat ~/.config/direnv/direnvrc`) |

## Use a dev shell without adopting NixOS

A project `devShell` can provide pinned compilers and tools on macOS or another Linux distribution without managing the host operating system. This is a low-friction entry point for teams: define dependencies in the repository, run `nix develop`, and keep service dependencies separate from the host. For integration services, decide whether a local container runtime is simpler than running those services from Nix; the shell and service lifecycle can be composed, but that does not make Docker or Kubernetes APIs available automatically. Reference: [per-project development environments with Nix](https://mtlynch.io/notes/nix-dev-environment/).

## Bring auxiliary services into a development workflow

A development environment can include short-lived databases or message brokers alongside the compiler and application tooling. Replacing Compose entirely with Nix can reduce setup friction and fit teams already using Nix, but it also means the service lifecycle and networking need to be maintained in project code. Keep a conventional container-based path where contributors or CI lack Nix support, and ensure test data is disposable. Example tradeoffs: [replacing Docker Compose for development](https://nixos.asia/en/blog/replacing-docker-compose) and [Colima, Nix, and Kubernetes on macOS](https://dev.to/doriancodes/colima-k8s-nix-setup-mpn).
