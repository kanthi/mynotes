---
title: '10. Project: NixOS Monorepo Build Farm & Attic/Harmonia Binary Cache'
---

# Project: NixOS Monorepo Build Farm & Attic/Harmonia Binary Cache

Build a polyglot **Nix Flake monorepo** packaging **Rust**, **C++**, and **Python** services together, wired into **GitHub Actions** CI checks (`nix flake check`, per-package builds) that push signed NAR closures to an **Attic** or **Harmonia** binary cache so developer workstations and production deployments never recompile unchanged closures.

## Architecture

```text
Polyglot Monorepo (flake.nix)
   ├── services/ingest-rs/   (Rust via crane / buildRustPackage)
   ├── services/codec-cpp/   (C++20 via stdenv.mkDerivation + cmake + ninja)
   └── services/planner-py/  (Python 3.14 via buildPythonApplication / uv2nix)
          │
          ▼  GitHub Actions CI Matrix (nix build .#<pkg> --json)
   Attic / Harmonia Binary Cache (Ed25519 signed closures over HTTPS)
          │
          ▼  Developer Laptops & NixOS Hosts (extra-substituters + trusted-public-keys)
   Instant cache hits (0s local compile on unchanged services)
```

## Step 1: Polyglot Flake Packaging Rust, C++, and Python

Expose every service under `packages.<system>` plus a unified `checks.<system>` suite so CI evaluates and caches all targets uniformly:

```nix
# flake.nix
{
  description = "Polyglot Rust + C++ + Python Monorepo with Binary Cache";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachSystem [ "x86_64-linux" "aarch64-linux" ] (system:
      let
        pkgs = import nixpkgs { inherit system; };

        ingest-rs = pkgs.rustPlatform.buildRustPackage {
          pname = "ingest-rs";
          version = "0.1.0";
          src = ./services/ingest-rs;
          cargoLock.lockFile = ./services/ingest-rs/Cargo.lock;
        };

        codec-cpp = pkgs.stdenv.mkDerivation {
          pname = "codec-cpp";
          version = "0.1.0";
          src = ./services/codec-cpp;
          nativeBuildInputs = with pkgs; [ cmake ninja pkg-config ];
          buildInputs = with pkgs; [ zlib zstd ];
        };

        planner-py = pkgs.python314Packages.buildPythonApplication {
          pname = "planner-py";
          version = "0.1.0";
          pyproject = true;
          src = ./services/planner-py;
          build-system = with pkgs.python314Packages; [ hatchling ];
          dependencies = with pkgs.python314Packages; [ fastapi pydantic httpx ];
        };
      in {
        packages = {
          inherit ingest-rs codec-cpp planner-py;
          default = pkgs.symlinkJoin {
            name = "monorepo-bundle";
            paths = [ ingest-rs codec-cpp planner-py ];
          };
        };

        checks = {
          inherit ingest-rs codec-cpp planner-py;
        };

        devShells.default = pkgs.mkShell {
          packages = with pkgs; [ cargo rustc cmake ninja uv python314 ruff attic-client ];
        };
      });
}
```

## Step 2: Harmonia / Attic Server & GitHub Actions Push Workflow

Run Harmonia on your NixOS build host (for pull-through store serving) or Attic (`services.atticd`) for push-based CI uploads from GitHub Actions runners:

```yaml
# .github/workflows/nix-build-farm.yml
name: Monorepo Nix Build & Cache Push
on:
  push:
    branches: [main]
  pull_request:

jobs:
  build-and-cache:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        package: [ingest-rs, codec-cpp, planner-py]
    steps:
      - uses: actions/checkout@v4
      - uses: DeterminateSystems/nix-installer-action@main
      - name: Install Attic CLI and Configure Cache
        run: |
          nix profile install nixpkgs#attic-client
          attic login prod-cache https://cache.internal.example.net "${{ secrets.ATTIC_TOKEN }}"
          attic use prod-cache:monorepo
      - name: Build & Test Target
        run: nix build ".#${{ matrix.package }}" -L --print-out-paths > out-path.txt
      - name: Push Signed Closure on Main
        if: github.ref == 'refs/heads/main'
        run: attic push prod-cache:monorepo $(cat out-path.txt)
```

> [!TIP]
> Configure `nix.settings.extra-substituters` and `extra-trusted-public-keys` in your NixOS host modules and `nix.conf` so developers and staging nodes resolve `cache.internal.example.net` automatically without trusting arbitrary external caches.

## Acceptance Drills

- Edit only `services/planner-py/` on a branch, run `nix build .#default`, and confirm `ingest-rs` and `codec-cpp` fetch straight from Attic/Harmonia (`copying path ... from 'https://cache...'`) with zero recompilation.
- Run `nix flake check` locally and in CI across both `x86_64-linux` and `aarch64-linux` (or via remote builder) and verify deterministic output hashes.
- Clear the local store path with `nix store delete` for one package and verify a clean `nix build --max-jobs 0` restores it in seconds from the binary cache.
