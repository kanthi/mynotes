---
title: 'Chapter 7: Generics, Metaprogramming and Compile-Time Code'
---

# Chapter 7: Generics, Metaprogramming and Compile-Time Code

Most languages bolt metaprogramming on as a second, awkward sub-language (C macros, C++ template metaprogramming, Rust proc-macros). Mojo takes a radically unified approach: **compile-time metaprogramming is just Mojo**, evaluated directly inside the MLIR compiler using `comptime` and `[...]` parameters.

![Compile-Time Specialization Pipeline](../../images/diagram-mojo-comptime-pipeline.svg)

## Generic Functions and Structs

Any function or struct can accept **compile-time parameters** inside square brackets `[...]`. Unlike runtime generics that box values or use vtables, Mojo monomorphizes every distinct parameter combination into dedicated native code:

```mojo
struct Pair[First: Copyable & Movable, Second: Copyable & Movable]:
    var first: First
    var second: Second

    fn __init__(out self, var first: First, var second: Second):
        self.first = first^
        self.second = second^

fn swap[T: Movable](mut a: T, mut b: T):
    var tmp = a^
    a = b^
    b = tmp^

def main():
    var x = 10
    var y = 20
    swap(x, y)
    print("swapped:", x, y)

    var p = Pair[String, Int]("epoch", 42)
    print(p.first, p.second)
```

## Trait Constraints on Generics

Unconstrained type parameters cannot invoke arbitrary methods. Attaching **trait bounds** (`[T: Comparable & Writable]`) tells the compiler exactly which operations are valid—producing crisp compile-time errors at the call site rather than pages of C++-style template traces:

```mojo
fn clamp[T: Comparable & Copyable](value: T, lo: T, hi: T) -> T:
    if value < lo:
        return lo.copy()
    if value > hi:
        return hi.copy()
    return value.copy()
```

## `comptime` Evaluation and Declarations

In modern Mojo, `comptime` declares compile-time values, type aliases, and evaluated constants (replacing the legacy `alias` keyword):

```mojo
from sys.info import simd_width_of

comptime FloatVec = SIMD[DType.float32, simd_width_of[DType.float32]()]
comptime TILE_SIZE: Int = 64

fn unrolled_sum[N: Int](values: InlineArray[Int, N]) -> Int:
    var total = 0
    @parameter
    for i in range(N):
        total += values[i]
    return total
```

Because `N` is a compile-time parameter, `@parameter for` completely unrolls the loop before code generation—eliminating loop counters and branch checks for small fixed sizes.

## Compile-Time Reflection and Introspection

Mojo exposes target hardware and type properties directly to `comptime` expressions:

- **`@parameter if`:** Prunes dead code branches at compile time (e.g., selecting an AVX-512 path on x86-64 vs. a NEON path on Apple Silicon without paying any runtime `if` check).
- **`constrained[cond, msg]()`:** Emits a clean compile-time assertion if an invalid parameter is passed (for example, requiring a SIMD width to be a power of two).
- **`size_of[T]()` / `is_nvidia_gpu()` / `has_avx512f()`:** Lets generic numerical kernels specialize themselves automatically for the exact host or accelerator.

```mojo
from sys.info import has_neon, is_apple_silicon

fn select_backend() -> String:
    @parameter
    if is_apple_silicon() and has_neon():
        return "ARM64 NEON"
    else:
        return "Generic x86/ARM64"
```

## Metaprogramming Patterns and Pitfalls

### High-Value Patterns

- **Parameterizing by `DType` and `width`:** Write one `relu[dt: DType, W: Int]` kernel that works for `Float16`, `BFloat16`, `Float32`, and `Float64`.
- **Compile-time dimension checks:** Encode matrix tile dimensions (`TILE_M`, `TILE_N`, `TILE_K`) in `[...]` so invalid tiling fails to compile rather than segfaulting at runtime.

### Pitfalls to Avoid

1. **Monomorphization bloat:** Parameterizing over hundreds of distinct runtime-like values (e.g., array lengths `1..1000`) balloons binary size and compile times. Keep compile-time parameters small (dtypes, tile sizes, SIMD widths).
2. **Over-engineering trivial code:** If a normal runtime `for` loop is already auto-vectorized or not on a hot path, don't wrap it in `@parameter for`.

## Chapter Summary

- Square brackets `[...]` carry compile-time types and constants; trait bounds keep generic APIs type-safe and readable.
- `comptime` defines compile-time constants and type aliases evaluated by the MLIR compiler.
- `@parameter if`, `@parameter for`, and `constrained[...]` eliminate runtime branching and specialize kernels for exact target hardware.
- Keep compile-time parameter spaces bounded to prevent binary bloat.
