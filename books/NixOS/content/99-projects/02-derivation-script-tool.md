---
title: 'Project 2: Script tool derivation'
---
# Project 2 — Real script tool with deps and wrap

Packaging a shell or interpreted script in Nix fails silently if you only copy the script into `$out/bin`. On a target machine—or inside a minimal container or `systemd` unit—utilities like `jq`, `curl`, or `rg` may not exist on `PATH`, or the host may supply incompatible versions (such as BusyBox or macOS BSD variants). A production Nix package binds its exact `/nix/store` runtime dependencies directly to the executable via wrapper scripts.

## The script to package

Consider `repo-audit`, a Bash utility that queries a JSON endpoint or local manifest, filters results with `jq`, and scans files with `ripgrep` (`rg`):

```text
project-02/
├── flake.nix
├── default.nix
└── bin/
    └── repo-audit
```

```bash
#!/usr/bin/env bash
# bin/repo-audit
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "usage: repo-audit <directory>" >&2
  exit 2
fi

target="$1"
matches="$(rg --json "TODO|FIXME" "$target" | jq -s '[.[] | select(.type == "match")] | length')"
jq -n --arg dir "$target" --argjson count "$matches" '{directory: $dir, todo_count: $count}'
```

## Approach 1: `stdenv.mkDerivation` with `makeWrapper`

When packaging an existing script file from an upstream repository, use `stdenv.mkDerivation` with `makeWrapper` (or `makeBinaryWrapper`) in `nativeBuildInputs`, and wire `shellcheck` into `nativeCheckInputs` for automated linting during `checkPhase`.

```nix
# default.nix
{
  lib,
  stdenv,
  makeBinaryWrapper,
  shellcheck,
  bash,
  coreutils,
  jq,
  ripgrep,
}:

let
  runtimeDeps = [
    coreutils
    jq
    ripgrep
  ];
in
stdenv.mkDerivation (finalAttrs: {
  pname = "repo-audit";
  version = "0.1.0";

  src = ./bin;

  nativeBuildInputs = [ makeBinaryWrapper ];
  buildInputs = [ bash ];
  nativeCheckInputs = [ shellcheck ];

  dontBuild = true;
  doCheck = true;

  checkPhase = ''
    runHook preCheck
    shellcheck repo-audit
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    install -Dm755 repo-audit "$out/bin/repo-audit"
    wrapProgram "$out/bin/repo-audit" \
      --prefix PATH : "${lib.makeBinPath runtimeDeps}"
    runHook postInstall
  '';

  meta = {
    description = "Audit repository TODO/FIXME counts as JSON";
    license = lib.licenses.mit;
    mainProgram = "repo-audit";
    platforms = lib.platforms.unix;
  };
})
```

### Key design choices

- **`makeBinaryWrapper` vs `makeWrapper`**: `makeWrapper` generates a Bash wrapper script around the target, whereas `makeBinaryWrapper` compiles a small C binary wrapper. Binary wrappers avoid extra shell startup overhead, preserve `argv[0]` cleanly, and work reliably when used as shebang interpreters or under restricted environments.
- **`buildInputs = [ bash ]`**: `fixupPhase` runs `patchShebangs` automatically, rewriting `#!/usr/bin/env bash` to `#!/nix/store/<hash>-bash-.../bin/bash`. Because `bash` is a runtime dependency of the target platform, it belongs in `buildInputs` rather than `nativeBuildInputs`.
- **`--prefix PATH` vs `--set PATH`**: `--prefix PATH` places the Nix-managed `jq`, `rg`, and `coreutils` ahead of the caller's `PATH` while still allowing the script to invoke user-configured tools (like `$EDITOR` or `git`) if needed. Use `--set PATH` only when complete isolation from host binaries is mandatory.

## Approach 2: `pkgs.writeShellApplication`

When the script lives directly inside your Nix codebase rather than an upstream tarball, `pkgs.writeShellApplication` eliminates the boilerplate: it automatically injects `set -euo pipefail`, prepends `runtimeInputs` to `PATH`, and runs `shellcheck` during build.

```nix
# Inside flake.nix or a module
{ pkgs }:
pkgs.writeShellApplication {
  name = "repo-audit";
  runtimeInputs = with pkgs; [
    coreutils
    jq
    ripgrep
  ];
  text = ''
    if [[ $# -lt 1 ]]; then
      echo "usage: repo-audit <directory>" >&2
      exit 2
    fi

    target="$1"
    matches="$(rg --json "TODO|FIXME" "$target" | jq -s '[.[] | select(.type == "match")] | length')"
    jq -n --arg dir "$target" --argjson count "$matches" '{directory: $dir, todo_count: $count}'
  '';
}
```

> [!TIP]
> `writeShellApplication` enforces `shellcheck` by default and fails the build on any lint warning. If you intentionally need to pass extra flags or disable a specific rule, use `derivationArgs` or `excludeShellChecks`.

## Flake wiring and isolation test

```nix
# flake.nix
{
  description = "Project 2: Script tool derivation";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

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
          repo-audit = pkgs.callPackage ./default.nix { };
          default = self.packages.${system}.repo-audit;
        }
      );

      checks = forAllSystems (system: {
        package = self.packages.${system}.repo-audit;
      });
    };
}
```

Verify runtime isolation by stripping the environment with `env -i`:

```bash
git add flake.nix default.nix bin/repo-audit
nix build .#repo-audit

# Execute with an empty PATH to prove all dependencies resolve from /nix/store
env -i PATH=/nonexistent ./result/bin/repo-audit ./bin
```

Expected output:

```json
{
  "directory": "./bin",
  "todo_count": 0
}
```

## Failure modes

### `patchShebangs` leaves `#!/usr/bin/env bash` unpatched

If `bash` (or `python3`, `perl`, etc.) is omitted from `buildInputs`, `patchShebangs` cannot find an interpreter for the host platform and leaves `/usr/bin/env` in place, which fails inside minimal containers or `systemd` sandboxes without `/usr/bin/env`.

**Fix:** Declare the interpreter in `buildInputs` and verify with `head -n1 ./result/bin/.repo-audit-wrapped` after building.

### `wrapProgram` called twice or on a symlink

Running `wrapProgram` on a symlink or wrapping an already-wrapped binary produces recursive wrapper chains or broken relative paths.

**Fix:** Always install the real file into `$out/bin/<name>` first, or use `wrapProgram` only once inside `installPhase`. If the package provides multiple binaries sharing the same environment, use `symlinkJoin` with `wrapProgram` or wrap each real binary individually.

### Undeclared `coreutils` or `gnugrep` failures in `systemd` services

Scripts often work interactively on a workstation because `/run/current-system/sw/bin` provides `sed`, `awk`, and `grep`, then fail when run from a `systemd` service with a restricted `PATH`.

**Fix:** Always test with `env -i PATH=/nonexistent ./result/bin/<tool>` during development, and include `coreutils`, `gnused`, `gawk`, and `gnugrep` in `runtimeDeps` whenever the script invokes them.

Continue to [Project 3 — Language package](03-derivation-language-package.md) for ecosystem-specific builders (`buildGoModule`, `buildRustPackage`, `buildPythonApplication`).
