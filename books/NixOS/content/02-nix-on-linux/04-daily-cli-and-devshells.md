---
title: Daily CLI, flakes, and devShells
---

# Daily CLI, flakes, and devShells

On a Linux workstation, most day-to-day Nix usage revolves around three operations: running one-off tools without polluting your user profile, entering pinned per-repository `devShell`s, and automating shell activation with `direnv` and `nix-direnv`.

## Ephemeral tools with `nix run` and `nix shell`

Instead of installing rarely used utilities globally, fetch and execute them on demand:

```bash
# Run a single command from nixpkgs without modifying your profile
nix run nixpkgs#jq -- --version

# Open a subshell with multiple temporary tools on PATH
nix shell nixpkgs#ripgrep nixpkgs#fd nixpkgs#hyperfine

# Search nixpkgs (caches the evaluated index locally after the first run)
nix search nixpkgs ripgrep
```

- `nix run` executes the package's `meta.mainProgram` (or `bin/<pname>`) directly, forwarding arguments after `--`.
- `nix shell` prepends the requested packages' `bin/` directories to `PATH` in a fresh subshell. Exiting the shell leaves your environment untouched, and the closures remain cached in `/nix/store` until the next `nix store gc`.

## Writing a `flake.nix` for project `devShells`

A repository `flake.nix` pins exact toolchains and system libraries in `flake.lock` so every developer and CI runner gets identical versions. You do not need third-party helper libraries to support both `x86_64-linux` and `aarch64-linux`:

```nix
{
  description = "Service build and development environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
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
            go_1_24
            golangci-lint
            pkg-config
            openssl
            sqlite
          ];

          env = {
            CGO_ENABLED = "1";
          };

          shellHook = ''
            export GOPATH="$PWD/.gopath"
          '';
        };
      });
    };
}
```

### Key `mkShell` mechanics

- `packages` adds tools to `PATH` and automatically populates `PKG_CONFIG_PATH` and C/C++ compiler flags for libraries that provide `dev` outputs (such as `openssl` and `sqlite`).
- `env` sets environment variables cleanly without shell quoting issues.
- `shellHook` runs bash commands when entering the shell (keep it fast and idempotent).

Commit both `flake.nix` and `flake.lock` to Git:

```bash
git add flake.nix
nix flake lock
git add flake.lock
```

To update `nixpkgs` later, run `nix flake update` (or `nix flake lock --update-input nixpkgs` for a single input) and commit the updated `flake.lock`.

## Entering and automating `devShells`

### Interactive and CI invocation

```bash
# Enter the default devShell interactively
nix develop

# Keep your preferred interactive shell (zsh/fish) instead of bash
nix develop -c "$SHELL"

# Run a single non-interactive command (ideal for CI and Makefiles)
nix develop --command go test ./...
```

### Instant activation with `direnv` and `nix-direnv`

Running `nix develop` manually in every terminal slows down daily work, and raw `direnv` `use_flake` re-evaluates Nix on every directory change and does not protect shell dependencies from garbage collection.

Install `direnv` and `nix-direnv` (either via your host package manager, `nix profile`, or [Home Manager](05-home-manager-standalone.md)), hook `direnv` into your shell (`eval "$(direnv hook zsh)"`), and enable `nix-direnv` in `~/.config/direnv/direnvrc`:

```bash
# ~/.config/direnv/direnvrc
source_url "https://raw.githubusercontent.com/nix-community/nix-direnv/3.0.6/direnvrc" \
  "sha256-RYcUJaRMf8oF5LznDrlCXbkOQrywm0HDv1VjYGaJGdM="
```

In your repository root, create `.envrc`:

```bash
# .envrc
use flake
```

Authorize it once and ignore `.direnv/` in Git:

```bash
echo ".direnv/" >> .gitignore
direnv allow
```

`nix-direnv` caches the evaluated environment in `.direnv/` and registers an indirect GC root so `nix store gc` never deletes your active project's compilers. Subsequent `cd` transitions load the environment in milliseconds, and `direnv` automatically reloads when `flake.nix` or `flake.lock` changes.

> [!TIP]
> If your `devShell` imports helper `.nix` files (for example `nix/shell.nix`), add `watch_file nix/shell.nix` to `.envrc` so `direnv` invalidates its cache when those files change.

## Common failure modes

### `error: path '/nix/store/.../flake.nix' does not exist`

When a directory is a Git repository, Nix copies **only Git-tracked files** (staged or committed) into `/nix/store` before evaluating `flake.nix`. Untracked files are invisible to the evaluator. Stage new files before running `nix develop` or `nix build`:

```bash
git add flake.nix
```

### Unfree packages fail inside `nix develop`

By default, `nixpkgs` rejects packages with unfree licenses (such as `terraform` or proprietary SDKs). Rather than requiring every developer to pass `--impure` with `NIXPKGS_ALLOW_UNFREE=1`, configure `allowUnfree` explicitly in `flake.nix`:

```nix
import nixpkgs {
  inherit system;
  config.allowUnfree = true;
}
```

### Dynamic libraries missing for precompiled binaries (`pip`, `npm`, `cargo`)

`mkShell` configures `PKG_CONFIG_PATH` and compiler wrappers for **compiling** C/Rust/Go code against Nix libraries. Precompiled third-party binaries downloaded by `pip` or `npm` (not built by Nix) still expect libraries in `/lib64` or `LD_LIBRARY_PATH` and may fail with `libstdc++.so.6: cannot open shared object file`. Prefer Nix-packaged dependencies (`python3.withPackages`), or export `LD_LIBRARY_PATH = lib.makeLibraryPath [ stdenv.cc.cc.lib zlib ]` only when running unpatched external binaries.

Additional references: [Some notes on using Nix](https://jvns.ca/blog/2023/02/28/some-notes-on-using-nix/).
