---
title: Multi-Language Development Environments
---

# Multi-Language Development Environments

Polyglot repositories—a Rust backend with a TypeScript frontend, Python ML tooling calling C++ shared libraries, or a Go CLI embedding CGO dependencies—expose subtle linking and `PATH` issues on NixOS. Because `/nix/store` isolates libraries rather than placing them in `/usr/lib`, a polyglot `devShell` must explicitly wire compilers, `pkg-config`, dynamic library paths, and language-specific package managers.

## `mkShell` vs. `mkShellNoCC`

`pkgs.mkShell` includes `stdenv` (GCC/Clang, `binutils`, `coreutils`, `gnugrep`). `pkgs.mkShellNoCC` omits the C compiler toolchain, keeping closure size smaller for pure TypeScript, Go (`CGO_ENABLED=0`), or pure Python projects.

Use `pkgs.mkShell` whenever any language ecosystem compiles native extensions:

- **Rust**: crates using `cc`, `bindgen`, or `openssl-sys`
- **Python**: `uv` or `pip` building wheels from source (`cffi`, `cryptography`, `numpy`)
- **Node.js**: native addons built via `node-gyp`
- **Go**: `CGO_ENABLED=1` (SQLite drivers, RocksDB bindings, eBPF/pcap wrappers)

## Native Dependencies and Dynamic Linking

In `mkShell`, `packages` (an alias for `nativeBuildInputs`) puts binaries on `PATH` and runs setup hooks such as `pkg-config`. Libraries needed by `pkg-config` or C linkers (headers and `.so` files) belong in `buildInputs` or `packages` when `pkg-config` is present, so the `pkg-config` setup hook populates `PKG_CONFIG_PATH` automatically:

```nix
pkgs.mkShell {
  nativeBuildInputs = with pkgs; [
    pkg-config
    cmake
  ];
  buildInputs = with pkgs; [
    openssl
    postgresql.lib
    zlib
  ];
}
```

### Handling Prebuilt Python Wheels and Native Binaries

Prebuilt Python wheels installed via `uv` or `pip` often link against `libstdc++.so.6`, `zlib`, or `libgcc_s.so.1` expecting them on the dynamic linker search path. On NixOS, `NIX_LD` (when `programs.nix-ld.enable = true` is set on the host) or `LD_LIBRARY_PATH` inside the `devShell` supplies those shared objects:

```nix
# Inside mkShell
env = {
  LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
    pkgs.stdenv.cc.cc.lib
    pkgs.zlib
    pkgs.openssl
  ];
};
```

> [!WARNING]
> Setting `LD_LIBRARY_PATH` globally in `home.sessionVariables` can break system binaries built against different library versions. Scope `LD_LIBRARY_PATH` strictly to the project `devShell` where prebuilt third-party binaries require it.

## Polyglot Flake Example: Rust + TypeScript + Python

The following `flake.nix` combines a Rust API, a `pnpm` TypeScript frontend, and a `uv`-managed Python data pipeline in one reproducible `devShell`:

```nix
# flake.nix
{
  description = "Polyglot workspace: Rust + TypeScript + Python";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, rust-overlay }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system:
        f (import nixpkgs {
          inherit system;
          overlays = [ rust-overlay.overlays.default ];
        })
      );
    in
    {
      devShells = forAllSystems (pkgs:
        let
          rustToolchain = pkgs.rust-bin.stable.latest.default.override {
            extensions = [ "rust-src" "rust-analyzer" "clippy" ];
          };
        in
        {
          default = pkgs.mkShell {
            nativeBuildInputs = with pkgs; [
              pkg-config
              clang
              mold
            ];

            buildInputs = with pkgs; [
              openssl
              sqlite
            ];

            packages = with pkgs; [
              # Rust
              rustToolchain
              cargo-nextest

              # TypeScript / Node
              nodejs_22
              pnpm

              # Python
              python313
              uv
              ruff

              # Shared tooling
              just
              jq
            ];

            env = {
              RUST_SRC_PATH = "${rustToolchain}/lib/rustlib/src/rust/library";
              UV_PYTHON = "${pkgs.python313}/bin/python3";
              UV_PYTHON_DOWNLOADS = "never";
              LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
                pkgs.stdenv.cc.cc.lib
                pkgs.zlib
              ];
            };

            shellHook = ''
              export PATH="$PWD/frontend/node_modules/.bin:$PATH"
            '';
          };
        });
    };
}
```

Key design choices in this configuration:

1. **`UV_PYTHON_DOWNLOADS = "never"` and `UV_PYTHON`**: forces `uv` to use the Nix-pinned Python interpreter instead of downloading an unpatched FHS Python binary into `~/.local/share/uv`.
2. **`rust-overlay` with `nixpkgs.follows`**: pins the exact Rust toolchain version and includes `rust-src` so `rust-analyzer` resolves standard library definitions without `rustup`.
3. **`mold` linker**: dramatically speeds up incremental Rust debug builds on Linux; activate it in `.cargo/config.toml` (`linker = "clang"`, `rustflags = ["-C", "link-arg=-fuse-ld=mold"]`).

## Composing Separate Language Shells

In larger monorepos, loading Rust, Python, and Node toolchains for every contributor slows shell startup and increases closure size. Expose per-service shells and compose a `default` shell from them using `inputsFrom`:

```nix
# Inside forAllSystems
let
  backendShell = pkgs.mkShell {
    packages = with pkgs; [ go gopls golangci-lint ];
  };
  frontendShell = pkgs.mkShellNoCC {
    packages = with pkgs; [ nodejs_22 pnpm typescript-language-server ];
  };
in
{
  backend = backendShell;
  frontend = frontendShell;
  default = pkgs.mkShell {
    inputsFrom = [ backendShell frontendShell ];
    packages = with pkgs; [ just ];
  };
}
```

Developers working only on the frontend can put `use flake .#frontend` in `frontend/.envrc` (or their local `.envrc`), while CI and full-stack developers use `.#default`.

> [!TIP]
> Avoid `inputsFrom` when two sub-shells define conflicting `shellHook` or `env` values where order matters; `inputsFrom` merges `nativeBuildInputs` and `buildInputs` cleanly, whereas `env` and `shellHook` from referenced derivations are not always combined identically across all Nix versions. Use `flake-parts` or `lib.mergeAttrsList` when composing complex hooks.

## Common Failure Modes

| Symptom | Root Cause | Resolution |
|---|---|---|
| `uv` or `pip` wheel fails with `libstdc++.so.6: cannot open shared object file` | Native C++ extension in wheel cannot locate GCC runtime library | Add `pkgs.stdenv.cc.cc.lib` to `LD_LIBRARY_PATH` via `pkgs.lib.makeLibraryPath` |
| `openssl-sys` or `pkg-config` fails with `Could not find directory of OpenSSL` | `pkg-config` missing from `nativeBuildInputs`, or `openssl.dev` headers absent | Include `pkg-config` in `nativeBuildInputs` and `openssl` in `buildInputs` |
| `rust-analyzer` fails to index `std` | `RUST_SRC_PATH` unset or `rust-src` extension omitted | Add `"rust-src"` to `rustToolchain` extensions and export `RUST_SRC_PATH` |
| `uv` downloads a standalone Python binary that fails with `ENOENT` | `uv` defaults to downloading `python-build-standalone` binaries | Set `UV_PYTHON_DOWNLOADS = "never"` and `UV_PYTHON = "${pkgs.python313}/bin/python3"` |
| `cargo` or `npm` writes caches outside the repo and fills `$HOME` | Shared `CARGO_HOME` or `npm_config_cache` across incompatible toolchains | Scope `CARGO_HOME` or `UV_CACHE_DIR` if toolchain isolation is required |

## Project shells for toolchains and language servers

A per-project `devShell` makes compilers, language servers, formatters, and native libraries available without changing the host profile. For C and C++, include the compiler, CMake or the project's build tool, `pkg-config`, and the libraries the project links against; configure the editor's language server to use the same compiler flags and generated compile database as the build. Elixir shells similarly need a matched Erlang/OTP and Elixir toolchain, while less common or rapidly changing languages may need a pinned source build when the package set lags upstream. Keep the shell's inputs aligned with CI so editor diagnostics and automated builds see the same dependencies. Examples: [C development environments](https://www.reddit.com/r/NixOS/comments/1f84piu/guide_producing_a_good_c_development_environment/), [Elixir with flakes](https://www.mathiaspolligkeit.com/dev-environment-setup-with-nix-on-macos/), and [bootstrapping Hare](https://honza.pokorny.ca/2023/03/bootstrapping-a-hare-development-environment-with-nix/).

## Choosing a shell interface

For a one-off tool, `nix shell` is quick and leaves the project untouched. A checked-in `shell.nix` is convenient for older workflows; a flake `devShell` adds pinned inputs and a named, shareable interface. A project can use `direnv` to activate that shell on directory entry, but the activation file should remain transparent and safe to evaluate. These approaches compose well with documentation or static-site projects: pin the Node or Go toolchain and build tools in the shell, then keep the site's own dependency lockfile as a separate layer. See [four development-shell patterns](https://michael.stapelberg.ch/posts/2025-07-27-dev-shells-with-nix-4-quick-examples/) and [Nix with Astro and flake-parts](https://blog.eigenvalue.net/2024-astro-starlight-with-nix/).
