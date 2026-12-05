---
title: 'Chapter 10: Interoperability with Python and C'
---

# Chapter 10: Interoperability with Python and C

No systems language succeeds in isolation. Mojo's killer adoption advantage is that you do not need to rewrite your entire Python or C codebase on day one: you can call Python libraries directly from Mojo, expose compiled Mojo functions as native Python extension modules, and invoke C shared libraries directly through Mojo's Foreign Function Interface (FFI).

![Mojo Interoperability with Python and C](../../images/diagram-mojo-python-c-interop.svg)

## Calling Python from Mojo

Using `Python.import_module`, a Mojo program can import any installed Python package (NumPy, Pandas, Matplotlib, PyTorch, Hugging Face) from the active Pixi environment:

```mojo
from python import Python

def main() raises:
    var np = Python.import_module("numpy")
    var arr = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32)
    var mean_val = np.mean(arr)
    print("NumPy mean from Mojo:", mean_val)
```

`PythonObject` wraps CPython objects dynamically, so operations on it execute through CPython's C API. Use this for orchestration, plotting, data loading, and glue—then extract raw data or pointers for Mojo's hot loops.

## Exposing Mojo Functions to Python

To accelerate an existing Python application, compile a Mojo module into a shared library (`.so` / `.dylib`) using `PythonModuleBuilder` so Python can `import` it natively with zero `pybind11` boilerplate:

```mojo
from python import PythonObject
from python.bindings import PythonModuleBuilder
from os import abort

fn fast_dot_py(a: PythonObject, b: PythonObject) raises -> PythonObject:
    var n = Int(len(a))
    var total: Float64 = 0.0
    for i in range(n):
        total += Float64(a[i]) * Float64(b[i])
    return PythonObject(total)

@export
fn PyInit_fastmath() -> PythonObject:
    try:
        var m = PythonModuleBuilder("fastmath")
        m.def_function[fast_dot_py]("fast_dot", docstring="Compute dot product in Mojo")
        return m.finalize()
    except e:
        abort(String("failed to build module: ", e))
```

Build the extension and import it from Python:

```bash
pixi run mojo build fastmath.mojo --emit shared-lib -o fastmath.so
pixi run python -c "import fastmath; print(fastmath.fast_dot([1, 2, 3], [4, 5, 6]))"
```

## The Foreign Function Interface for C

Mojo calls native C functions directly via `external_call` (for symbols already linked like `libc`) or `OwnedDLHandle` (for dynamically loaded `.so`/`.dylib` libraries):

```mojo
from sys.ffi import external_call, OwnedDLHandle

def main() raises:
    # Call standard C abs() directly with zero wrapper overhead
    var res = external_call["abs", Int32](Int32(-42))
    print("libc abs(-42) =", res)

    # Dynamic library example (Linux: libc.so.6, macOS: libSystem.B.dylib)
    var lib = OwnedDLHandle("libSystem.B.dylib")
    var c_strlen = lib.get_function[fn(UnsafePointer[UInt8]) -> Int]("strlen")
    var msg = String("hello c abi")
    print("strlen =", c_strlen(msg.unsafe_ptr()))
```

When passing pointers to C, verify C struct field types (`Int32`, `Float64`, `UInt8`), null termination for C strings, and lifetime guarantees so Mojo's ASAP destruction does not free a buffer while C is still reading it.

## Building Hybrid Python-Mojo Systems

A clean production hybrid architecture splits responsibilities along clear lines:

- **Python owns:** CLI/web frameworks (FastAPI), experiment tracking, dataset loaders, visualization, and high-level model configs.
- **Mojo owns:** Tokenizers, custom attention/quantization kernels, feature engineering pipelines, binary parsers, and simulation loops.
- **Boundary contract:** Exchange contiguous memory buffers (NumPy arrays via raw data pointer or DLPack) rather than converting millions of boxed Python ints one by one.

## When to Use Interop and When Not To

| Scenario | Recommended Approach |
|---|---|
| Calling `matplotlib` once at the end of a simulation | `Python.import_module` — zero performance impact |
| Calling `PythonObject` inside a 10M-iteration inner loop | **Avoid** — CPython boxing destroys Mojo's speed; pass a contiguous buffer instead |
| Reusing battle-tested C crypto, compression (`zstd`), or SQLite | C FFI (`external_call` / `OwnedDLHandle`) wrapped in a safe Mojo struct |
| New high-throughput data or AI kernel from scratch | Pure Mojo — full SIMD, ownership safety, and GPU portability |

## Chapter Summary

- `Python.import_module` gives Mojo instant access to the Python ecosystem; `PythonModuleBuilder` exposes compiled Mojo modules directly to Python.
- `external_call` and `OwnedDLHandle` provide zero-overhead C ABI interoperability.
- Cross the Python/Mojo boundary once per batch or tensor—never inside a tight per-element loop.
