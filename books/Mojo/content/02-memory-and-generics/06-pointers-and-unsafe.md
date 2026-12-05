---
title: 'Chapter 6: Pointers, Unsafe Code and Low-Level Control'
---

# Chapter 6: Pointers, Unsafe Code and Low-Level Control

Most Mojo code never touches a raw address. Yet when you build custom containers, interface with C libraries, align buffers for AVX-512, or launch GPU kernels, you need direct memory control. Mojo provides a disciplined **pointer safety ladder** so you only drop down to unsafe primitives when strictly necessary.

![The Mojo Pointer Ladder](../../images/diagram-mojo-pointer-ladder.svg)

## Why Pointers in a Safe Language?

Stack values have fixed compile-time sizes and single-scope ownership. Four real-world scenarios require heap indirection or raw addresses:

1. **Recursive data structures** (linked lists, ASTs, trees) whose size cannot be known statically.
2. **Shared ownership** across threads or graphs where no single scope outlives all readers.
3. **Custom memory layouts** (arena allocators, cache-line-aligned SIMD buffers, lock-free rings).
4. **Hardware & FFI boundaries** (C ABI structs, `mmap`, DMA, and GPU device memory).

## `OwnedPointer` and Heap Allocation

`OwnedPointer[T]` is Mojo's safe single-owner heap box (analogous to Rust's `Box<T>` or C++'s `std::unique_ptr<T>`). It is guaranteed non-null and frees its heap allocation automatically when destroyed:

```mojo
from memory import OwnedPointer

struct Node:
    var value: Int

    fn __init__(out self, value: Int):
        self.value = value

def main():
    var ptr = OwnedPointer(Node(42))
    print("boxed value:", ptr[].value)
    ptr[].value = 99
    print("updated:", ptr[].value)
    # Automatically freed here via ASAP destruction
```

## `ArcPointer` and Shared Ownership

When multiple owners need concurrent read access to the same heap value—such as immutable model configuration shared across worker threads—use `ArcPointer[T]` (Atomic Reference Counted pointer):

```mojo
from memory import ArcPointer

def main():
    var config = ArcPointer(String("fp16-batch-32"))
    var worker_ref = config.copy()  # Atomic refcount increment; zero string copy
    print("main  :", config[])
    print("worker:", worker_ref[])
    # Freed deterministically when the last ArcPointer drops
```

Avoid reference cycles between `ArcPointer`s, as cyclic graphs will keep their reference counts above zero.

## `UnsafePointer`: Escaping the Safety Net

When you need raw pointer arithmetic, uninitialized memory, or C FFI, Mojo provides `UnsafePointer` (note: in **Mojo 1.2+**, `Pointer` unifies safe and `unsafe_*` operations, with `UnsafePointer` retained as a compatibility alias).

With raw pointers, **you** uphold four invariants:

1. Never dereference a null, unaligned, or out-of-bounds address.
2. Initialize every slot before reading it (`init_pointee_move` / `unsafe_write`).
3. Destroy initialized pointees (`destroy_pointee`) before freeing the allocation.
4. Free every allocation exactly once (`free()` / `dealloc`).

```mojo
from memory import UnsafePointer

def main():
    var n = 4
    var ptr = UnsafePointer[Int].alloc(n)

    for i in range(n):
        (ptr + i).init_pointee_move((i + 1) * 10)

    var total = 0
    for i in range(n):
        total += ptr[i]

    for i in range(n):
        (ptr + i).destroy_pointee()
    ptr.free()

    print("sum from raw buffer:", total)
```

## Memory Layout and Alignment Control

CPU SIMD units and GPU memory controllers perform best when data starts on natural alignment boundaries (e.g., 32 bytes for AVX2, 64 bytes for AVX-512 and CPU cache lines):

```mojo
from sys.info import align_of, size_of

struct AlignedSample:
    var timestamp: Int64   # 8 bytes
    var value: Float64     # 8 bytes
    var flags: UInt32      # 4 bytes (+ 4 bytes tail padding -> 24 bytes total)

def main():
    print("size :", size_of[AlignedSample]())
    print("align:", align_of[AlignedSample]())
```

Order struct fields from largest alignment to smallest to eliminate wasted internal padding—especially critical when storing millions of records in a `List`.

## The Trade-offs of Unsafe Code

- **Encapsulate unsafe code behind a tiny safe boundary:** Build a safe `struct RingBuffer[T]` that owns its raw allocation, validates bounds in safe methods, and frees everything in `__del__`.
- **Never leak raw pointers across public APIs** when a `Span[T]`, `List[T]`, or `OwnedPointer[T]` expresses the same contract safely.
- **Audit every unsafe block** for exception/error paths (`raises`) so an early error never leaks memory.

## Chapter Summary

- Climb the pointer ladder only as high as needed: **Stack value → `OwnedPointer` → `ArcPointer` → `UnsafePointer`/`Pointer`**.
- `OwnedPointer` and `ArcPointer` give safe, deterministic heap ownership without manual `free()`.
- Inspect `size_of[T]()` and `align_of[T]()` to pack hot structs cleanly for cache lines and SIMD registers.
- Always wrap raw pointer manipulation inside safe RAII structs with deterministic `__del__` cleanup.
