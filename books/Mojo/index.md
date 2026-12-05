---
unnumbered: true
---

# Mojo

**A Complete Guide to the Mojo Language for High-Performance Computing and AI Development**

Mojo unites Python-inspired syntax with systems-level control, deterministic ownership without garbage collection, compile-time metaprogramming, portable SIMD vectorization, and first-class GPU kernel programming—all powered by an MLIR compiler stack.

![Mojo Architecture: Python Ergonomics to Bare-Metal Accelerators](images/diagram-mojo-stack-overview.svg)

## Learning Path

1. **Introduction:** [The Case for Mojo](content/00-introduction/01-the-case-for-mojo.md) — why AI and systems code hit a performance wall and how Mojo bridges Python and hardware.
2. **Volume I — Foundations & Core Language:** [Getting Started](content/01-foundations/01-getting-started.md), [Language Fundamentals](content/01-foundations/02-language-fundamentals.md), [Functions and Modules](content/01-foundations/03-functions-and-modules.md), and [Types, Structs and Traits](content/01-foundations/04-structs-and-traits.md).
3. **Volume II — Memory Safety, Ownership & Metaprogramming:** [Ownership, Borrowing and Memory Safety](content/02-memory-and-generics/05-ownership-and-borrowing.md), [Pointers, Unsafe Code and Low-Level Control](content/02-memory-and-generics/06-pointers-and-unsafe.md), and [Generics, Metaprogramming and Compile-Time Code](content/02-memory-and-generics/07-generics-and-metaprogramming.md).
4. **Volume III — Standard Library, Errors & Interoperability:** [Collections, Strings and Data Handling](content/03-stdlib-and-interop/08-collections-strings-io.md), [Error Handling and Resource Management](content/03-stdlib-and-interop/09-error-handling.md), and [Interoperability with Python and C](content/03-stdlib-and-interop/10-python-and-c-interop.md).
5. **Volume IV — High-Performance Computing & GPU:** [SIMD, Parallelism and CPU Optimization](content/04-hpc-and-gpu/11-simd-and-parallelism.md) and [GPU Programming and Heterogeneous Computing](content/04-hpc-and-gpu/12-gpu-programming.md).
6. **Volume V — Tooling, Production Systems & Path Forward:** [Testing, Debugging and Tooling](content/05-production-and-tooling/13-testing-debugging-tooling.md), [Building Production Systems in Mojo](content/05-production-and-tooling/14-production-systems.md), and [Conclusion: The Future of Mojo](content/05-production-and-tooling/15-conclusion.md).

## Modern Mojo Baseline

Examples in this book target **Mojo 1.0–1.2** (open-source Apache 2.0 with LLVM exceptions) using **Pixi** (`pixi.toml`) for project environments, `var`/`read`/`mut` argument conventions, `comptime` declarations, `TestSuite`, and `DeviceContext` GPU kernels. Where older tutorials used legacy keywords (`let`, `borrowed`, `inout`, `owned`, `alias`), each chapter notes the exact modern mapping.
