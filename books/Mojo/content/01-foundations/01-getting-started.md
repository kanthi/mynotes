---
title: 'Chapter 1: Getting Started with Mojo'
---

# Chapter 1: Getting Started with Mojo

Getting a clean, reproducible toolchain on day one prevents hours of environment drift later. Mojo uses **Pixi** (an open-source Conda/PyPI environment manager) as its official project and toolchain runner across macOS and Linux (including Windows via WSL2).

## Installing Mojo on Your System

### System Prerequisites

- **macOS:** Apple Silicon (M1 or newer), macOS 13+, Xcode Command Line Tools (`xcode-select --install`).
- **Linux:** Ubuntu 22.04+ (or compatible distro with `glibc >= 2.34`), x86-64 (SSE4.2+) or ARM64, minimum 8 GiB RAM.
- **Windows:** Run inside **WSL2** (Ubuntu terminal); native PowerShell/CMD is not supported for the Mojo compiler.

### Installing Pixi and Creating a Workspace

Install Pixi once globally:

```bash
curl -fsSL https://pixi.sh/install.sh | sh
exec $SHELL
pixi --version
```

Create a new Mojo project directory with Modular's channel configured:

```bash
pixi init mojo-guide \
  -c "https://conda.modular.com/max" \
  -c "conda-forge"
cd mojo-guide
pixi add mojo
```

Verify the compiler inside the workspace:

```bash
pixi run mojo --version
```

> [!TIP]
> If your team already uses `uv` for Python-heavy repositories, you can also install the `mojo` wheel inside a `uv` virtual environment (`uv add mojo`), though **Pixi** remains the recommended default because it pins C/C++ system libraries, LLDB, and GPU runtime dependencies alongside Mojo.

## Setting Up Your Development Environment

1. **VS Code Extension:** Install the official **Mojo** extension from Modular in VS Code. It integrates the Mojo Language Server (`mojo-lsp-server`) for inline type hints, go-to-definition, hover docs, and LLDB debugging.
2. **Select the Pixi Environment:** Open your project folder in VS Code and point the Mojo extension to the `.pixi/envs/default` environment so the LSP resolves your exact installed standard library version.
3. **Formatting & Shell Ergonomics:** Use `pixi run mojo format .` to auto-format source files with Mojo's canonical formatter, and run `pixi shell` whenever you want `mojo` directly on your terminal `PATH`.

## Running and Building Mojo Programs

Mojo supports three execution modes from the same CLI:

| Command | Mode | When to Use |
|---|---|---|
| `pixi run mojo run main.mojo` | JIT compile & execute | Fast edit-run iteration during development |
| `pixi run mojo build main.mojo -o app` | Ahead-of-time native binary | Production deployment, benchmarking, distribution |
| `pixi run mojo` | Interactive REPL | Quick expression and API experiments |

For release builds, pass optimization flags explicitly when benchmarking:

```bash
pixi run mojo build -O3 main.mojo -o app
./app
```

## Your First Mojo Program: Beyond Hello World

Rather than stopping at `print("Hello, world!")`, let's write a small, idiomatic Mojo program that inspects your hardware, defines a stack-allocated `struct`, and computes summary statistics over a typed `List[Float64]`.

Save this as `stats.mojo`:

```mojo
from sys.info import num_logical_cores, simd_width_of

struct Stats:
    var count: Int
    var mean: Float64
    var min_val: Float64
    var max_val: Float64

    fn __init__(out self, count: Int, mean: Float64, min_val: Float64, max_val: Float64):
        self.count = count
        self.mean = mean
        self.min_val = min_val
        self.max_val = max_val

def summarize(values: List[Float64]) -> Stats:
    if len(values) == 0:
        return Stats(0, 0.0, 0.0, 0.0)

    var total: Float64 = 0.0
    var lo = values[0]
    var hi = values[0]

    for i in range(len(values)):
        var v = values[i]
        total += v
        if v < lo:
            lo = v
        if v > hi:
            hi = v

    return Stats(len(values), total / Float64(len(values)), lo, hi)

def main():
    var latencies_ms = [Float64(1.4), 0.9, 2.8, 1.1, 0.7, 3.2]
    var s = summarize(latencies_ms)
    print("Logical CPU cores:", num_logical_cores())
    print("Float64 SIMD width:", simd_width_of[DType.float64]())
    print("Count:", s.count, "Mean(ms):", s.mean, "Min:", s.min_val, "Max:", s.max_val)
```

Run and compile it:

```bash
pixi run mojo run stats.mojo
pixi run mojo build -O3 stats.mojo -o stats
./stats
```

## Chapter Summary

- **Pixi** (`pixi.toml` + `pixi.lock`) is the standard way to install Mojo and lock reproducible project environments across macOS and Linux/WSL2.
- `mojo run` provides rapid JIT iteration, while `mojo build -O3` produces standalone native executables with zero interpreter overhead.
- Even simple Mojo programs combine familiar Python-like control flow with stack-allocated `struct` types and compile-time hardware queries.
