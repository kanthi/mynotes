---
title: Debugging builds
---

# Debugging builds

When a derivation fails inside Nix's sandbox, guessing from memory wastes time. Effective debugging follows a strict escalation ladder: read the full build log, inspect the derivation's exact inputs, reproduce the phases locally, and—when sandbox isolation itself is the culprit—attach directly to the failing build namespace.

## Reading logs and inspecting derivations

### Streaming and retrieving build logs

```bash
# Stream full build logs live during a build
nix build -L .#my-package

# Retrieve the cached build log of a previously built or failed derivation
nix log .#my-package

# Retrieve the log for a specific store path or .drv path
nix log /nix/store/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-my-package-1.0.0.drv
```

### Inspecting the exact derivation inputs

Before reproducing a failure, verify what Nix actually passed to the builder (`env`, `inputDrvs`, `outputs`, `builder`):

```bash
# Print the derivation JSON
nix derivation show .#my-package

# Compare two derivations to see why a rebuild or failure occurred
nix run nixpkgs#nix-diff -- \
  $(nix path-info --derivation .#working) \
  $(nix path-info --derivation .#broken)
```

`nix derivation show` reveals whether `nativeBuildInputs`, `buildInputs`, `configureFlags`, or `env` actually contain what you intended.

## Reproducing phases with `--keep-failed` and `nix develop`

### Inspecting a failed build directory (`--keep-failed`)

Pass `--keep-failed` (`-K`) to preserve the temporary build directory when a derivation fails:

```bash
nix build -L --keep-failed .#my-package
```

Nix prints the preserved directory path at the end of the failure output:

```text
note: keeping build directory '/tmp/nix-build-my-package-1.0.0.drv-0'
```

Inside that directory, `env-vars` holds the exact environment variables exported by `stdenv` before the failure. You can inspect generated `CMakeCache.txt`, `config.log`, or compiler outputs directly.

### Stepping through phases interactively with `nix develop`

`nix develop` drops you into a shell with the derivation's `nativeBuildInputs`, `buildInputs`, and `stdenv` hooks loaded. Run each phase manually inside a clean temporary directory:

```bash
mkdir -p /tmp/debug-my-pkg && cd /tmp/debug-my-pkg
nix develop .#my-package --command bash -c '
  unpackPhase
  cd "$sourceRoot"
  patchPhase
  configurePhase
  buildPhase
'
```

Or enter `nix develop .#my-package` interactively and run `genericBuild` or individual phases (`eval "$configurePhase"` / `configurePhase`).

> [!WARNING]
> `nix develop` runs in your host environment, not the build sandbox: it has network access, your `$HOME`, and host environment variables. A command that succeeds in `nix develop` can still fail in `nix build` if it touches `/etc`, `$HOME`, or the network. Use `nix develop -i` (ignore environment) to get closer to sandbox behavior.

## Attaching inside the live sandbox with `breakpointHook` and `cntr`

When a build succeeds in `nix develop` but fails inside `nix build`'s strict Linux namespace, use `breakpointHook` with `cntr` to inspect the **exact** sandbox state at the moment of failure.

1. Add `breakpointHook` to `nativeBuildInputs` temporarily:

```nix
nativeBuildInputs = [
  pkgs.breakpointHook
  pkgs.cmake
];
```

2. Run `nix build .#my-package` as root (or with `sudo` / daemon access so `cntr` can enter the `nixbld` user namespace). When the build fails, `breakpointHook` pauses the sandbox and prints the PID and `cntr` attach command:

```text
build failed in buildPhase with exit code 1
To attach, run:
  sudo cntr attach -t command 123456
```

3. Run the printed `sudo cntr attach` command in another terminal. You get an interactive shell inside the live build sandbox with full access to `/build`, `/nix/store`, and your host tools under `/var/lib/cntr`.

> [!IMPORTANT]
> Remove `breakpointHook` from `nativeBuildInputs` once you finish debugging—a derivation containing `breakpointHook` will hang any CI runner on failure waiting for `cntr` to attach.

## Debugging compiler wrappers, `RPATH`, and runtime crashes

### Tracing compiler and linker wrapper flags (`NIX_DEBUG`)

Nixpkgs wraps `gcc`, `clang`, and `ld` with shell scripts (`cc-wrapper`) that inject `-I`, `-L`, and `-rpath` flags from `nativeBuildInputs` and `buildInputs`. To print every flag the wrapper adds, set `NIX_DEBUG`:

```nix
env.NIX_DEBUG = 1;
```

Levels go up to `7` for full shell-level tracing of the wrapper script.

### Diagnosing missing shared libraries and `RPATH` issues

If a binary builds cleanly but crashes at runtime with `error while loading shared libraries: libfoo.so: cannot open shared object file`, inspect its dynamic section:

```bash
# List dynamic dependencies and where the dynamic linker resolves them
ldd ./result/bin/my-app

# Inspect RUNPATH / RPATH directly
patchelf --print-rpath ./result/bin/my-app

# Inspect NEEDED entries and interpreter (ELF PT_INTERP)
readelf -d ./result/bin/my-app | grep -E 'NEEDED|RUNPATH|RPATH'
```

Common causes:
- The library was in `nativeBuildInputs` instead of `buildInputs`, so `cc-wrapper` did not add its `/nix/store/.../lib` to `RPATH`.
- `autoPatchelfHook` was needed (for prebuilt binaries) and omitted.
- A plugin is loaded dynamically via `dlopen()` at runtime; `dlopen` targets are not visible in `NEEDED` entries and require wrapping with `makeWrapper --prefix LD_LIBRARY_PATH : "${lib.makeLibraryPath [ ... ]}"` or patching the source with the full `/nix/store/...` library path.

## Failure modes and operational traps

- **`--keep-failed` filling `/tmp`**: Failed builds with large source trees (`chromium`, `llvm`, `linux`) leave gigabytes in `/tmp/nix-build-*`. Clean them up after debugging.
- **Forgetting `cd "$sourceRoot"` in manual phase reproduction**: `unpackPhase` sets `$sourceRoot` and leaves you in the parent directory; running `patchPhase` or `configurePhase` without `cd "$sourceRoot"` fails with missing files.
- **Debugging with `nix build --sandbox false`**: Disabling the sandbox hides impure host dependencies (`/usr/include`, `/bin/bash`, host libraries) and produces derivations that fail on every other machine. Use `breakpointHook` + `cntr` instead of disabling the sandbox.

## Cross-references

- Phase order and `stdenv` hooks: [stdenv and build phases](01-stdenv-phases.md)
- Complex CMake, Meson, Autotools, and Bazel build systems: [Debugging complex build systems in Nix](19-debugging-complex-build-systems.md)
- Enforcing closure hygiene after fixing `RPATH`: [Multiple outputs](06-multiple-outputs.md)
