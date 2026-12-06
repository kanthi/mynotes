---
title: Language ecosystems (part B)
---

# Language ecosystems (part B)

Interpreted and frontend ecosystems—Python and Node.js—present a different packaging problem from Rust or Go. Instead of producing a single static or dynamically linked ELF binary, they ship collections of modules that resolve each other at runtime via `PYTHONPATH` or `node_modules`. Nixpkgs isolates each application's runtime dependency graph using wrapper scripts so packages never collide in a global `site-packages` or `node_modules` directory.

## Python with `buildPythonPackage` and `buildPythonApplication`

Nixpkgs provides two primary Python builders under `python3Packages`:

| Builder | Intended target | Runtime dependency behavior |
| :--- | :--- | :--- |
| `buildPythonPackage` | Libraries imported by other Python code | Exposes `site-packages` and propagates `dependencies` to downstream Python environments (`python3.withPackages`) |
| `buildPythonApplication` | Standalone CLI tools and services | Wraps executables in `$out/bin` with an isolated `PYTHONPATH` and hides internal libraries from `propagatedBuildInputs` leakage |

### Modern PEP 517/518 `buildPythonApplication` example

Legacy nixpkgs expressions used `format = "setuptools";` and `propagatedBuildInputs`. Current nixpkgs (25.05/26.05) uses `pyproject = true;`, `build-system`, and `dependencies`:

```nix
{
  lib,
  python3Packages,
  fetchFromGitHub,
}:

python3Packages.buildPythonApplication (finalAttrs: {
  pname = "example-py";
  version = "0.9.3";
  pyproject = true;

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-py";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  build-system = with python3Packages; [
    hatchling
  ];

  dependencies = with python3Packages; [
    click
    httpx
    pydantic
  ];

  nativeCheckInputs = with python3Packages; [
    pytestCheckHook
  ];

  pythonImportsCheck = [ "example_py" ];

  meta = {
    description = "Example Python CLI";
    license = lib.licenses.mit;
    mainProgram = "example-py";
  };
})
```

### Key Python hooks and attributes

- **`build-system`**: Build-time PEP 517 backends (`setuptools`, `hatchling`, `flit-core`, `poetry-core`, `pdm-backend`, `uv-build`). These belong in `build-system` (which maps to `nativeBuildInputs`), not `dependencies`.
- **`dependencies`**: Runtime Python packages required when the library is imported or the CLI runs.
- **`optional-dependencies`**: Optional extras (for example `optional-dependencies.s3 = [ boto3 ];`) that downstream callers can select.
- **`pythonRelaxDepsHook`**: Relaxes overly strict upper-bound version pins in `pyproject.toml` (such as `pydantic<2.9`) without maintaining manual patches:

```nix
  nativeBuildInputs = with python3Packages; [
    pythonRelaxDepsHook
  ];

  pythonRelaxDeps = [ "pydantic" ];
```

- **`pythonImportsCheck`**: Runs `python -c "import ..."` in `installCheckPhase` after the wheel is installed into `$out`, catching missing runtime `dependencies` even when `doCheck = false`.

### Hybrid Python + Rust extensions (`maturin`)

Packages using PyO3 / `maturin` combine `rustPlatform` with `buildPythonPackage`:

```nix
  nativeBuildInputs = [
    rustPlatform.cargoSetupHook
    rustPlatform.maturinBuildHook
  ];

  cargoDeps = rustPlatform.fetchCargoVendor {
    inherit (finalAttrs) pname version src;
    hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
  };
```

## Node.js with `buildNpmPackage`

`buildNpmPackage` packages Node.js applications and libraries that ship a `package-lock.json` (lockfile v2 or v3). It uses `fetchNpmDeps` as an FOD to cache every tarball listed in `package-lock.json`, then runs `npm ci --offline` inside the sandbox.

### Complete `buildNpmPackage` example

```nix
{
  lib,
  buildNpmPackage,
  fetchFromGitHub,
}:

buildNpmPackage (finalAttrs: {
  pname = "example-web";
  version = "3.1.0";

  src = fetchFromGitHub {
    owner = "example";
    repo = "example-web";
    tag = "v${finalAttrs.version}";
    hash = "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
  };

  npmDepsHash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";

  # Needed if the build script writes into npm's cache directory
  makeCacheWritable = true;

  # Omit if package.json already defines a "build" script; set true for pure JS packages with no build step
  dontNpmBuild = false;

  meta = {
    description = "Example Node.js CLI";
    license = lib.licenses.isc;
    mainProgram = "example-web";
  };
})
```

To compute `npmDepsHash`, set `npmDepsHash = lib.fakeHash;` and run `nix build`, or run `prefetch-npm-deps`:

```bash
nix run nixpkgs#prefetch-npm-deps -- ./package-lock.json
```

### Handling missing `package-lock.json` or native addons

- **Upstream omitted `package-lock.json`**: Generate it locally with `npm install --package-lock-only`, commit `package-lock.json` next to `package.nix`, and pass:

```nix
  postPatch = ''
    cp ${./package-lock.json} package-lock.json
  '';

  npmDeps = fetchNpmDeps {
    inherit (finalAttrs) pname version src;
    postPatch = finalAttrs.postPatch;
    hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
  };
```

- **Native C/C++ addons (`node-gyp`)**: Add `python3` and `pkg-config` to `nativeBuildInputs`, plus required C libraries to `buildInputs`. `buildNpmPackage` automatically points `npm_config_nodedir` to nixpkgs' Node.js headers so `node-gyp` never attempts a network download.

## Comparing the ecosystem pattern

Across Rust, Go, Python, and Node.js, nixpkgs applies the same structural decomposition:

| Ecosystem | Lockfile | Vendor FOD | Offline build hook | Runtime isolation |
| :--- | :--- | :--- | :--- | :--- |
| Rust | `Cargo.lock` | `fetchCargoVendor` (`cargoHash`) | `cargoBuildHook` (`--frozen --offline`) | Static/dynamic ELF binary |
| Go | `go.mod` + `go.sum` | `goModules` (`vendorHash`) | `goBuildHook` (`-mod=vendor` or `GOPROXY=file://`) | Static/Cgo ELF binary |
| Python | nixpkgs package set (`python3Packages`) | Individual `fetchPypi`/`fetchFromGitHub` | `pypaBuildHook` + `pypaInstallHook` | Wrapped `PYTHONPATH` per app |
| Node.js | `package-lock.json` | `fetchNpmDeps` (`npmDepsHash`) | `npmConfigHook` (`npm ci --offline`) | Bundled `node_modules` in `$out/lib` + wrapper |

## Failure modes and diagnostics

### Python: `ModuleNotFoundError` at runtime after a passing build

If a dependency is listed in `nativeBuildInputs` instead of `dependencies`, it is available during `buildPhase` and `checkPhase` on the build host, but omitted from the final runtime wrapper. Always list runtime Python imports in `dependencies` and verify with `pythonImportsCheck`.

### Python: `pytest` imports the local source tree instead of `$out`

When `src` has a top-level package directory (for example `example_py/`) rather than a `src/` layout, `pytest` adds `.` to `sys.path` and tests the unbuilt source tree instead of the installed wheel—which can mask missing data files or broken C extensions. Use `pythonImportsCheck` and, where needed, `preCheck = "rm -rf example_py";` (for pure C-extension packages) or `pytestFlagsArray` to target installed paths.

### Node.js: `npm ci` fails with `EACCES` or `EROFS`

`npm` sometimes attempts to write lock or log files into `npm_config_cache` even when `--offline` is passed. If the build fails with read-only filesystem errors inside `.npm`, set `makeCacheWritable = true;`.

### Node.js: Upstream uses `pnpm` or `yarn` instead of `npm`

`buildNpmPackage` expects `package-lock.json`. For `pnpm-lock.yaml`, use `pnpm.fetchDeps` + `pnpmConfigHook` (with `pnpm.configHook` in `nativeBuildInputs`); for `yarn.lock`, use `fetchYarnDeps` + `yarnConfigHook`. Do not convert a `pnpm` monorepo into a synthetic `package-lock.json` unless upstream supports `npm` directly.

## Cross-references

- Rust and Go two-stage FOD patterns: [Language ecosystems (part A)](03-language-ecosystems-a.md)
- Overriding Python and Node.js attributes: [Patching and overrides](05-patching-overrides.md)
- Debugging failing checks and wrappers: [Debugging builds](07-debug-builds.md)

## Private JavaScript dependencies in reproducible builds

A normal Nix build cannot fetch private npm packages from the network during its sandboxed build phase. Fetch credentials must not be embedded in the derivation or resulting store path. A safer design obtains private dependencies in an authenticated, controlled prefetch or CI stage, records content hashes, and supplies the resulting source as a fixed input to the offline build. Scope tokens to read-only package access, avoid printing them in logs, and test that a clean build succeeds without ambient credentials. Reference: [building JS/TS projects with private dependencies](https://blog.tymscar.com/posts/nixprivatenpmrepos/).

## Package a desktop application with several upstream components

A desktop product may ship a daemon, command-line tools, and a GUI built with a separate framework. Package the components independently when their build systems or update cadence differ, then combine their outputs with a wrapper or `symlinkJoin` so users receive one coherent application. Keep the GUI's runtime libraries and desktop metadata in the final closure, and make the update process refresh source hashes, language lockfiles, and dependency hashes together. Example: [packaging Multipass's Flutter GUI](https://jnsgr.uk/2025/01/packaging-multipass-flutter-app-for-nix/).
