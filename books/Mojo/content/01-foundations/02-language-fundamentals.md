---
title: 'Chapter 2: Language Fundamentals'
---

# Chapter 2: Language Fundamentals

Mojo looks like Python on the surface, but its type system and variable model are designed for ahead-of-time native compilation. Mastering variables, primitive types, and control flow early makes ownership and generics feel natural later.

## Variables, Constants and Mutability

In modern Mojo (1.0+), every local runtime variable is declared with `var` (the legacy `let` keyword from early previews was removed). Compile-time constants use `comptime`:

```mojo
comptime MAX_RETRIES: Int = 3
comptime PI: Float64 = 3.141592653589793

def main():
    var count = 10            # Type inferred as Int
    var ratio: Float64 = 0.75 # Explicit type annotation
    count += 1
    # count = "ten"           # Compile-time error: Int cannot become String
    print(count, ratio, MAX_RETRIES, PI)
```

Once a variable's type is bound—either explicitly or via inference on first assignment—it cannot change type later in the same scope.

## Primitive Types and Type System Basics

Mojo separates machine-word integers from fixed-width numeric types (`DType`) used in SIMD and GPU buffers:

| Type | Size / Semantics | Typical Use |
|---|---|---|
| `Int` / `UInt` | Pointer-sized signed/unsigned integer (64-bit on modern CPUs) | Loop indices, lengths, general counts |
| `Int8`, `Int16`, `Int32`, `Int64` | Fixed-width signed integers (`SIMD[DType.intN, 1]`) | Binary protocols, quantized weights, C FFI |
| `UInt8`, `UInt16`, `UInt32`, `UInt64` | Fixed-width unsigned integers | Raw bytes, bitmasks, pixel buffers |
| `Float16`, `BFloat16`, `Float32`, `Float64` | IEEE 754 / Brain floating-point scalars | ML inference (`bf16`/`f16`), HPC (`f32`/`f64`) |
| `Bool` | 1-byte boolean (`True` / `False`) | Branch conditions, predicates |
| `String` | Owned UTF-8 mutable string | Text processing and diagnostics |

A key insight in Mojo is that scalar numeric types like `Float32` are actually **1-lane SIMD vectors** (`SIMD[DType.float32, 1]`). That unification means the exact same mathematical operations scale seamlessly from a single scalar to 16-wide vector registers.

## Operators and Expressions

Mojo supports standard Python arithmetic, bitwise, comparison, and boolean operators, with strict compile-time type checking (explicitly cast between differing numeric widths):

```mojo
def main():
    var a: Int = 17
    var b: Int = 5
    print("floor div:", a // b, "mod:", a % b, "true div:", Float64(a) / Float64(b))

    var mask: UInt8 = 0b0000_1111
    var shifted = (mask << 4) | 0b0000_0010
    print("bitmask:", shifted)

    # Ternary conditional expression
    var status = "high" if a > 10 else "low"
    print("status:", status)
```

## Control Flow: Conditionals and Loops

Mojo provides `if`/`elif`/`else`, `while`, and `for ... in` loops, plus `break` and `continue`:

```mojo
def classify_and_sum(limit: Int) -> Int:
    var total = 0
    for i in range(1, limit + 1):
        if i % 15 == 0:
            continue
        elif i % 2 == 0:
            total += i
        else:
            total += 1
    return total

def main():
    var n = 20
    print("result:", classify_and_sum(n))

    var countdown = 3
    while countdown > 0:
        print("T-minus", countdown)
        countdown -= 1
```

In Chapter 7, you will also meet `@parameter if` and `@parameter for`—compile-time control flow that folds branches and unrolls loops before machine code is emitted.

## Mojo vs Python: Key Differences in the Basics

| Feature | Python | Mojo |
|---|---|---|
| **Variable typing** | Dynamic per value; names can rebind to any type | Static per variable; inferred or annotated once |
| **Integer overflow** | Arbitrary-precision `int` (heap allocated) | Fixed machine-width `Int` (fast register arithmetic) |
| **Memory model** | Everything is a heap object reference | Value semantics on the stack by default |
| **Compilation** | Bytecode interpreted at runtime | Ahead-of-time compiled to native CPU/GPU code |
| **Runtime mutability** | Monkey-patching attributes and classes freely | Struct fields fixed at compile time for packed layout |

## Chapter Summary

- Use `var` for runtime variables and `comptime` for compile-time constants.
- Numeric scalars (`Int32`, `Float32`, `BFloat16`) are fixed-width, unboxed types unified with Mojo's `SIMD` model.
- Control flow mirrors Python's syntax (`if`/`elif`/`else`, `for`, `while`), while static typing catches mismatches at compile time rather than in production.
