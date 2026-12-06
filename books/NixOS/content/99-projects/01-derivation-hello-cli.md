---
title: 'Project 1: Hello CLI derivation'
---
# Project 1 — Package a tiny CLI with `stdenv.mkDerivation`

Every higher-level Nix language builder (`buildGoModule`, `buildRustPackage`, `buildPythonApplication`) wraps `stdenv.mkDerivation`. Building a small C CLI directly with `stdenv.mkDerivation` exposes the exact build phases, environment variables, and output layout rules that govern all Nix packages.

## Source layout

Create a minimal C program and a standard `Makefile` that respects `PREFIX` and `CC` rather than hardcoding `/usr/local` or `gcc`:

```text
project-01/
├── flake.nix
├── default.nix
└── src/
    ├── Makefile
    └── main.c
```

```c
// src/main.c
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char *argv[]) {
    const char *target = (argc > 1) ? argv[1] : "world";
    printf("hello, %s\n", target);
    return EXIT_SUCCESS;
}
```

```makefile
# src/Makefile
CC ?= cc
CFLAGS ?= -O2 -Wall -Wextra -Werror
PREFIX ?= /usr/local

all: greet

greet: main.c
	$(CC) $(CFLAGS) -o greet main.c

check: greet
	./greet nix | grep -qx "hello, nix"

install: greet
	install -Dm755 greet "$(DESTDIR)$(PREFIX)/bin/greet"

clean:
	rm -f greet

.PHONY: all check install clean
```

## The `callPackage` derivation

Separate the package definition (`default.nix`) from the flake wiring (`flake.nix`) using the standard `callPackage` pattern. This keeps the derivation reusable in overlays and `nixpkgs` PRs.

```nix
# default.nix
{
  lib,
  stdenv,
}:

stdenv.mkDerivation (finalAttrs: {
  pname = "greet";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ./src;
    fileset = lib.fileset.unions [
      ./src/Makefile
      ./src/main.c
    ];
  };

  # Enforce strict separation between build-time tools and host-target libraries
  strictDeps = true;

  makeFlags = [
    "PREFIX=$(out)"
  ];

  doCheck = true;

  meta = {
    description = "Minimal greeting CLI packaged with stdenv.mkDerivation";
    license = lib.licenses.mit;
    mainProgram = "greet";
    platforms = lib.platforms.unix;
  };
})
```

### Why `finalAttrs` and `lib.fileset` matter

- **`finalAttrs:` function argument**: Passing a function `finalAttrs: { ... }` instead of a plain attribute set allows `overrideAttrs` consumers to read the final overridden `version` or `src` cleanly.
- **`lib.fileset.toSource`**: Copying `./.` directly into `/nix/store` invalidates the build cache whenever `README.md`, `flake.nix`, or `.git` changes. `lib.fileset` hashes only `Makefile` and `main.c`.
- **`makeFlags = [ "PREFIX=$(out)" ]`**: Nix evaluates `out` as an environment variable inside the build sandbox pointing to `/nix/store/<hash>-greet-0.1.0`. Passing `PREFIX=$(out)` in `makeFlags` forwards it to both `buildPhase` and `installPhase`.

## Flake wiring and checks

```nix
# flake.nix
{
  description = "Project 1: Hello CLI derivation";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs supportedSystems;
    in
    {
      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          greet = pkgs.callPackage ./default.nix { };
          default = self.packages.${system}.greet;
        }
      );

      checks = forAllSystems (system: {
        package = self.packages.${system}.greet;
      });
    };
}
```

## Build, run, and inspect

Stage the files with Git and build the derivation:

```bash
git add flake.nix default.nix src/Makefile src/main.c
nix build .#greet
nix run .#greet -- nixos
```

Expected output:

```text
hello, nixos
```

Inspect the store output and dynamic library linkage:

```bash
ls -la result/bin/
ldd ./result/bin/greet
```

`ldd` confirms that `greet` is dynamically linked against `/nix/store/...-glibc-.../lib/libc.so.6` and uses the Nix-built dynamic linker (`/nix/store/...-glibc-.../lib/ld-linux-x86-64.so.2`) rather than `/lib64/ld-linux-x86-64.so.2`. That RPATH/interpreter patching happens automatically during `fixupPhase`.

## Failure modes and debugging

### `nix build` fails with `install: cannot create regular file '/usr/local/bin/greet': Permission denied`

Upstream `Makefile`s often default `PREFIX = /usr/local` with `=` instead of `?=`, or ignore `PREFIX` when `DESTDIR` is unset.

**Fix:** Pass `installFlags = [ "PREFIX=${placeholder "out"}" ];` (using `=` overrides non-`?=` assignments in GNU Make when passed as command-line arguments in `makeFlags` or `installFlags`).

### `nix run` fails with `error: unable to execute ... No such file or directory` or wrong binary name

`nix run` looks up `meta.mainProgram` first and falls back to `pname`. If the installed binary name differs from `pname` and `meta.mainProgram` is omitted, `nix run` fails.

**Fix:** Always set `meta.mainProgram` explicitly to the exact executable filename inside `$out/bin`.

### Interactive phase debugging

When a build fails mid-phase, inspect the exact sandbox environment using `nix develop`:

```bash
nix develop .#greet
unpackPhase
cd source
buildPhase
```

Running phases step-by-step inside `nix develop` exposes missing headers, compiler flags, or working directory assumptions without waiting for full sandbox teardowns.

Continue to [Project 2 — Real script tool with deps and wrap](02-derivation-script-tool.md) to package interpreted scripts with isolated runtime `PATH` dependencies.
