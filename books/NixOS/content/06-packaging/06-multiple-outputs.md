---
title: Multiple outputs
---

# Multiple outputs

By default, a Nix derivation produces a single output path at `$out`. If a C library installs shared objects, binaries, C headers, pkg-config files, and HTML documentation all into `$out`, then every runtime service that links against that library pulls headers, static archives, and documentation into its closure. Multiple outputs split a single build into separate `/nix/store` paths so runtime closures stay minimal.

## How `outputs` works in `stdenv.mkDerivation`

Declaring `outputs` creates one environment variable and one store path per output name. The first element is the default output (conventionally `"out"` or `"bin"`).

```nix
{
  lib,
  stdenv,
  fetchFromGitHub,
  cmake,
  pkg-config,
}:

stdenv.mkDerivation (finalAttrs: {
  pname = "example-lib";
  version = "1.4.0";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-lib";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  outputs = [ "out" "dev" "doc" "man" ];

  nativeBuildInputs = [
    cmake
    pkg-config
  ];

  meta = {
    description = "Example C library with split outputs";
    license = lib.licenses.mit;
  };
})
```

During the build, Nix exports `$out`, `$dev`, `$doc`, and `$man`, each pointing to its own `/nix/store/...-example-lib-1.4.0-<output>` path (`"out"` omits the suffix).

### Standard output names in nixpkgs

| Output name | Contents | Pulled into runtime closures? |
| :--- | :--- | :--- |
| `"bin"` | User-facing executables (when separated from libraries) | Yes, when installed in `PATH` or `systemPackages` |
| `"out"` | Default output: shared libraries (`lib/*.so*`) or binaries when `"bin"` is absent | Yes |
| `"dev"` | C/C++ headers (`include/`), `pkg-config` (`lib/pkgconfig/`), CMake configs (`lib/cmake/`), `.a` static libs | No (build-time only) |
| `"man"` | Manual pages (`share/man/`) | Only if `man` output is explicitly requested |
| `"doc"` | HTML/Markdown/info documentation (`share/doc/`) | No |

### Automatic splitting via `multiple-outputs.sh`

`stdenv` includes a `fixupPhase` hook (`multiple-outputs.sh`) that automatically moves standard directories to their matching outputs if those outputs are declared:

- `include/`, `lib/pkgconfig/`, `share/pkgconfig/`, `lib/cmake/`, `share/aclocal/`, and `*.a` static libraries move to `$dev` (or `$out` if `"dev"` is not in `outputs`).
- `share/man/` moves to `$man`.
- `share/doc/` and `share/gtk-doc/` move to `$doc`.
- `bin/` and `sbin/` move to `$bin` (when `"bin"` is in `outputs`).

When a custom build script installs files into non-standard locations, move them explicitly in `postInstall` using `moveToOutput`:

```nix
  postInstall = ''
    moveToOutput "share/gir-1.0" "$dev"
  '';
```

### Selecting outputs in downstream packages

By default, referencing `pkgs.example-lib` evaluates to its first output (`outputs` element 0). To reference another output explicitly, use attribute access: `pkgs.example-lib.dev` or `pkgs.example-lib.man`.

Inside `buildInputs`, `stdenv` automatically selects `.dev` (via `propagatedBuildOutputs`) when a package provides a `"dev"` output, while runtime references in compiled ELF `RPATH` entries point to `$out/lib`. As a result, a binary compiled against `example-lib` has a runtime dependency **only** on `example-lib` (`$out`), never on `example-lib.dev`.

## Auditing closure sizes and output references

Use `nix path-info` and `nix why-depends` to verify that split outputs actually shrank your runtime closure:

```bash
# Show closure size of each output
nix path-info -rsSh .#example-lib.out .#example-lib.dev .#example-lib.doc

# Check whether a runtime binary accidentally depends on a .dev output
nix why-depends .#my-app .#example-lib.dev
```

If `nix why-depends` prints a dependency chain from your runtime binary to `.dev`, inspect the files in that chain to see where the store path leaked.

## Enforcing closure hygiene with reference checks

`stdenv.mkDerivation` supports `disallowedReferences`, `disallowedRequisites`, and `allowedReferences` to fail a build immediately if an unwanted output leaks into `$out`:

```nix
  # Fail the build if $out retains any reference to $dev or gcc
  disallowedReferences = [ "dev" stdenv.cc ];
```

- `disallowedReferences`: checks **direct** references in the output's NAR.
- `disallowedRequisites`: checks **transitive** references across the entire closure.

## Failure modes and diagnostics

### Cyclic or leaked references between `out` and `dev`

The most common multiple-outputs bug occurs when a compiled library or binary embeds `-I/nix/store/...-dev/include` (for example, via `cc --version` flags, CMake `CMAKE_C_FLAGS`, or generated `config.h` strings) or when a wrapper script references `$dev`. Because Nix scans all output bytes for `/nix/store/<hash>` references, any string containing `$dev`'s store path forces `$dev` into the runtime closure of `$out`—or triggers a `cycle detected in references` error if `$dev` also references `$out`.

Fix this by stripping build-time `-I` paths from version/build-info strings in `postPatch` or `configureFlags`, and by running `nix why-depends` after splitting outputs.

### `outputs = [ "bin" "out" "dev" ]` breaking `pkg-config` or CMake

When `"bin"` is the first element in `outputs`, `pkgs.foo` resolves to `foo.bin`. Some downstream `buildInputs` hooks expect `foo.out` or `foo.dev` to be reachable via `propagatedBuildOutputs`. If a CMake or Autotools consumer fails to find libraries after you add `"bin"`, check `setOutputFlags = false;` or verify `dev` propagates `out` via `propagatedBuildInputs` / `outputs`.

### Empty output directory error

If you declare `"doc"` in `outputs` but the upstream build does not install anything into `share/doc/` (for example, because `doxygen` was not in `nativeBuildInputs`), `fixupPhase` still expects `$doc` to exist—or an explicit `moveToOutput` leaves `$doc` empty. Either add the doc generator or remove `"doc"` from `outputs`.

## Cross-references

- How `fixupPhase` processes outputs: [stdenv and build phases](01-stdenv-phases.md)
- Auditing closures and store paths: [Binary caches](09-binary-caches.md)
- Debugging leaked store references: [Debugging builds](07-debug-builds.md)
