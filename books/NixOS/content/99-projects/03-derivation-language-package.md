---
title: 'Project 3: Language package derivation'
---

# Project 3 — Package a Go or Python app with language helpers

Language ecosystems manage their own dependency graphs (`go.mod` / `go.sum`, `pyproject.toml` / lockfiles), which conflict with Nix's network-isolated build sandbox. Language builders solve this by splitting dependency fetching into a **Fixed-Output Derivation (FOD)**—where network access is permitted solely to produce a content-addressed output matching an expected cryptographic hash—and then running the actual compiler or wheel builder offline against that vendored store path.

```text
source + lockfile ──▶ FOD (network allowed, hash-checked) ──▶ vendor/wheels in /nix/store
                                                                      │
final binary / venv ◀── offline buildPhase (sandboxed, no network) ◀──┘
```

This project provides two complete, runnable tracks: **Track A** packages a Go CLI with `buildGoModule`, and **Track B** packages a Python CLI with `buildPythonApplication`. Both expose clean flake outputs (`packages.<system>.default`, `apps.<system>.default`, and `checks.<system>.*`) targeting `nixos-26.05`.

---

## Track A: Packaging a Go CLI with `buildGoModule`

`buildGoModule` wraps `stdenv.mkDerivation` with a two-stage pipeline: first it runs `go mod download` / `go mod vendor` inside a `goModules` FOD whose output hash is pinned by `vendorHash`, and then it executes `go build` and `go test` in a strictly offline sandbox using `-mod=vendor`.

### Minimal Go application layout

Create a working directory with a small CLI that embeds build-time version metadata via `-ldflags` and reads a third-party dependency so `go.sum` and `vendorHash` are exercised:

```text
go-healthcheck/
├── flake.nix
├── go.mod
├── go.sum
└── cmd/
    └── healthcheck/
        ├── main.go
        └── main_test.go
```

```go
// cmd/healthcheck/main.go
package main

import (
	"flag"
	"fmt"
	"net/http"
	"os"
	"time"
)

var version = "dev"

func checkURL(target string, timeout time.Duration) (int, error) {
	client := &http.Client{Timeout: timeout}
	resp, err := client.Get(target)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	return resp.StatusCode, nil
}

func main() {
	showVersion := flag.Bool("version", false, "print version and exit")
	timeout := flag.Duration("timeout", 3*time.Second, "HTTP request timeout")
	flag.Parse()

	if *showVersion {
		fmt.Println(version)
		return
	}

	if flag.NArg() != 1 {
		fmt.Fprintln(os.Stderr, "usage: healthcheck [--timeout 3s] <url>")
		os.Exit(2)
	}

	code, err := checkURL(flag.Arg(0), *timeout)
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
	fmt.Printf("OK %d\n", code)
	if code >= 400 {
		os.Exit(1)
	}
}
```

```go
// cmd/healthcheck/main_test.go
package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestCheckURL(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))
	defer srv.Close()

	code, err := checkURL(srv.URL, 2*time.Second)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if code != http.StatusNoContent {
		t.Fatalf("expected 204, got %d", code)
	}
}
```

Initialize `go.mod` before evaluating the flake:

```bash
go mod init example.com/healthcheck
go mod tidy
```

### Flake with `buildGoModule` and `finalAttrs`

Using the `finalAttrs:` pattern lets `version` be referenced cleanly in `ldflags` and `meta` without duplicating strings:

```nix
# flake.nix
{
  description = "Healthcheck Go CLI packaged with buildGoModule";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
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
          default = pkgs.buildGoModule (finalAttrs: {
            pname = "healthcheck";
            version = "0.1.0";

            src = pkgs.lib.cleanSource ./.;

            # Replace with lib.fakeHash on first build to discover the SRI hash.
            vendorHash = null;

            subPackages = [ "cmd/healthcheck" ];

            env.CGO_ENABLED = 0;

            ldflags = [
              "-s"
              "-w"
              "-X main.version=${finalAttrs.version}"
            ];

            meta = {
              description = "Minimal HTTP healthcheck CLI";
              mainProgram = "healthcheck";
              license = pkgs.lib.licenses.mit;
            };
          });
        });

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = pkgs.lib.getExe self.packages.${system}.default;
        };
      });

      checks = forAllSystems (system: {
        package = self.packages.${system}.default;
      });
    };
}
```

> [!NOTE]
> `vendorHash = null;` is valid only when `go.mod` has no external dependencies or when a `vendor/` directory is committed directly in `src`. As soon as you add an external module (for example `github.com/spf13/cobra`), set `vendorHash = pkgs.lib.fakeHash;` on the first build, copy the `got: sha256-...` SRI hash from the build failure, and pin it in `flake.nix`.

---

## Track B: Packaging a Python CLI with `buildPythonApplication`

Modern Python packaging in `nixpkgs` uses `pyproject = true` (PEP 517/518) with explicit `build-system` backends (`setuptools`, `hatchling`, `flit-core`, or `poetry-core`) instead of legacy `setup.py` hooks.

### Minimal Python application layout

```text
py-sysinfo/
├── flake.nix
├── pyproject.toml
├── src/
│   └── sysinfo_cli/
│       ├── __init__.py
│       └── cli.py
└── tests/
    └── test_cli.py
```

```toml
# pyproject.toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "sysinfo-cli"
version = "0.1.0"
description = "Declarative host summary CLI"
requires-python = ">=3.11"
dependencies = [
    "psutil>=5.9",
]

[project.scripts]
sysinfo-cli = "sysinfo_cli.cli:main"
```

```python
# src/sysinfo_cli/cli.py
import json
import platform
import psutil


def collect_summary() -> dict:
    mem = psutil.virtual_memory()
    return {
        "hostname": platform.node(),
        "kernel": platform.release(),
        "cpus": psutil.cpu_count(logical=True),
        "mem_total_mib": mem.total // (1024 * 1024),
    }


def main() -> None:
    print(json.dumps(collect_summary(), indent=2))


if __name__ == "__main__":
    main()
```

```python
# tests/test_cli.py
from sysinfo_cli.cli import collect_summary


def test_collect_summary_keys():
    data = collect_summary()
    assert "hostname" in data
    assert data["cpus"] >= 1
    assert data["mem_total_mib"] > 0
```

### Flake with `buildPythonApplication`

```nix
# flake.nix
{
  description = "Python CLI packaged with buildPythonApplication";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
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
          py = pkgs.python3Packages;
        in
        {
          default = py.buildPythonApplication (finalAttrs: {
            pname = "sysinfo-cli";
            version = "0.1.0";
            pyproject = true;

            src = pkgs.lib.cleanSource ./.;

            build-system = [ py.hatchling ];

            dependencies = [ py.psutil ];

            nativeCheckInputs = [ py.pytestCheckHook ];

            pythonImportsCheck = [ "sysinfo_cli.cli" ];

            meta = {
              description = "Declarative host summary CLI";
              mainProgram = "sysinfo-cli";
              license = pkgs.lib.licenses.mit;
            };
          });
        });

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = pkgs.lib.getExe self.packages.${system}.default;
        };
      });

      checks = forAllSystems (system: {
        package = self.packages.${system}.default;
      });
    };
}
```

> [!TIP]
> `buildPythonApplication` wraps console scripts in `bin/` so `PYTHONPATH` and `PATH` include all declared `dependencies` and `makeWrapperArgs`. Use `buildPythonPackage` instead when publishing a library meant to be imported by other Python derivations.

---

## Managing dependencies and FOD hashes

When a Go project has external dependencies or a Python package needs non-Python runtime binaries (such as `iproute2` or `jq`), follow these rules:

| Requirement | Go (`buildGoModule`) | Python (`buildPythonApplication`) |
|-------------|----------------------|-----------------------------------|
| Build-time codegen tools | `nativeBuildInputs` | `nativeBuildInputs` + `build-system` |
| Runtime shared libs (CGO / ctypes) | `buildInputs` (with `CGO_ENABLED = 1`) | `buildInputs` or `makeWrapperArgs` (`--prefix LD_LIBRARY_PATH`) |
| Runtime CLI subprocesses | `nativeBuildInputs = [ pkgs.makeWrapper ]` + `postInstall` `wrapProgram` | `makeWrapperArgs = [ "--prefix PATH : ${lib.makeBinPath [ pkgs.jq ]}" ]` |
| Dependency lock hash | `vendorHash` (FOD over `go.mod`/`go.sum`) | Resolved from `nixpkgs` `python3Packages` (no PyPI network FOD) |

For Python applications whose dependency versions cannot be satisfied by `nixpkgs`'s `python3Packages` set (for instance, fast-moving AI/ML stacks pinned via `uv.lock`), tools such as `uv2nix` or `pyproject.nix` translate `uv.lock` into per-wheel FODs without bypassing the Nix sandbox.

---

## Failure modes and diagnostics

1. **Stale `vendorHash` after updating `go.mod` / `go.sum`**
   - *Symptom*: `error: hash mismatch in fixed-output derivation '...-go-modules.drv'` or `go: updates to go.mod needed`.
   - *Fix*: Temporarily set `vendorHash = pkgs.lib.fakeHash;`, run `nix build`, copy the `got: sha256-...` string, and commit the updated hash alongside `go.sum`.
2. **CGO enabled without C toolchain or headers**
   - *Symptom*: `cgo: C compiler "gcc" not found` or `Package sqlite3 was not found in the pkg-config search path`.
   - *Fix*: Either disable CGO (`env.CGO_ENABLED = 0;`) for static Go binaries, or add `pkgs.pkg-config` to `nativeBuildInputs` and the C libraries to `buildInputs`.
3. **Python `ModuleNotFoundError` at runtime or during `pytestCheckHook`**
   - *Symptom*: `build` succeeds, but `nix run` fails with `No module named ...`, or `pythonImportsCheck` fails.
   - *Fix*: Ensure runtime imports are listed in `dependencies` (previously `propagatedBuildInputs`), not `nativeCheckInputs`. Confirm `src` layout matches `[tool.hatch.build.targets.wheel]` or `[tool.setuptools.packages.find]`.
4. **Tests attempting network I/O or writing to `$HOME`**
   - *Symptom*: `pytestCheckHook` or `go test` fails with `PermissionError: '/homeless-shelter'` or DNS resolution errors.
   - *Fix*: Set `preCheck = "export HOME=$TMPDIR";` and disable or mock network tests using `disabledTests` (Python) or `checkFlags = [ "-skip=TestOnline" ];` (Go).

---

## Verification

Run the full build, test suite, and runtime smoke test from the flake directory:

```bash
# Ensure all files are tracked by Git so flakes can see them
git add -A

# Build and run unit tests (checkPhase / pytestCheckHook)
nix build .#default

# Execute the packaged binary directly from the store
nix run .#default -- --version || nix run .#default

# Confirm minimal closure and absence of unexpected dynamic links (Go static binary)
nix path-info -Sh ./result
ldd ./result/bin/* || true

# Run all flake checks
nix flake check
```
