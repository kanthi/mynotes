---
title: 'Chapter 5: Ownership, Borrowing and Memory Safety'
---

# Chapter 5: Ownership, Borrowing and Memory Safety

Memory safety without a garbage collector is one of Mojo's defining breakthroughs. By tracking **who owns every value**, **who is borrowing it**, and **when its last use occurs**, the compiler eliminates use-after-free, double-free, and data races at compile time—while delivering C-level latency.

![Ownership, Origins, and Deterministic Destruction](../../images/diagram-mojo-ownership-origins.svg)

## The Problem with Garbage Collection

Tracing garbage collectors (Java, Go) and reference-counted runtimes (CPython) simplify memory management, but they introduce severe costs in HPC and AI systems:

- **Unpredictable tail latency:** Stop-the-world pauses or cascading refcount decrements jitter real-time inference pipelines.
- **Hidden memory overhead:** Every boxed object carries headers, refcounts, and GC metadata that thrash CPU caches.
- **Accelerator incompatibility:** GPUs cannot run a tracing garbage collector inside a kernel running across 100,000 threads.

## Ownership: One Owner Per Value

Every live value in Mojo has **exactly one owner** at any point in time. When that owner's lifetime ends—specifically, immediately after its **last use** (**ASAP destruction**)—Mojo automatically invokes its destructor (`__del__`):

```mojo
struct ScopedBuffer(Movable):
    var name: String

    fn __init__(out self, name: String):
        self.name = name
        print("alloc:", self.name)

    fn __del__(deinit self):
        print("free :", self.name)

def main():
    var buf = ScopedBuffer("weights-layer-1")
    print("using:", buf.name)
    # ASAP destruction fires __del__ right here—before the next line!
    print("after last use")
```

Unlike C++ RAII (which waits until the closing brace `}`), ASAP destruction reclaims memory and locks the instant a value is no longer needed.

## Borrowing: Immutable and Mutable References

Passing values by ownership everywhere would force endless moves or copies. Instead, functions **borrow** values:

- **Immutable borrows (`read`):** Any number of simultaneous read-only references may coexist; none may mutate the underlying value.
- **Mutable borrows (`mut`):** At most **one** mutable reference may exist at a time, and no immutable borrows may overlap with it.

This exclusivity invariant ("aliasing XOR mutability") prevents iterator invalidation and lets the MLIR compiler vectorize loops aggressively because it *proves* pointers do not alias.

## Lifetimes, Origins and Safety Guarantees

Mojo models borrow lifetimes using **Origins** (`Origin[mut=...]`). An origin tracks which variable(s) a reference points to and whether that reference is mutable:

```mojo
fn first_element[origin: Origin[mut=False]](
    ref [origin] items: List[Int]
) -> ref [origin] Int:
    return items[0]
```

Because the returned `ref [origin] Int` carries the exact origin of `items`, the compiler statically guarantees:

1. `items` cannot be destroyed while the returned reference is still in use.
2. `items` cannot be mutated (e.g., resized via `.append()`) while the read reference is live.

## Transferring Ownership and Move Semantics

Use the **transfer sigil (`^`)** to move a value into a new owner without copying its underlying heap buffer:

```mojo
fn take_ownership(var data: List[Int]) -> Int:
    return len(data)

def main():
    var big = [1, 2, 3, 4, 5]
    var n = take_ownership(big^)  # O(1) pointer move; 'big' is now uninitialized
    print("moved length:", n)
    # print(len(big))             # Compile-time error: use of uninitialized value
```

If you need to keep the original *and* pass an owned copy, call `.copy()` explicitly (`take_ownership(big.copy())`)—making allocation costs visible in code review.

## Value Semantics and Stack Allocation

Mojo embraces **value semantics**: assigning or copying a value produces an independent logical copy rather than silently sharing mutable state across aliases (the source of classic Python bugs like `b = a; b.append(1)` mutating `a`). Small structs live directly in registers or on the stack with zero heap allocator traffic.

## Common Ownership Pitfalls and How to Avoid Them

1. **Accidental copy in a hot loop:** Passing a large `List` or `String` to a `var` parameter without `^` or `.copy()` triggers either a compile error or an unexpected deep copy. *Fix:* accept `read` unless the function truly needs ownership.
2. **Holding a reference while mutating a container:** Taking a `ref` to `items[0]` and then calling `items.append(99)` violates exclusivity (resizing could reallocate the buffer). *Fix:* finish reading the reference before mutating.
3. **Forgetting ASAP destruction with raw pointers:** If you extract a raw pointer from an owned buffer, the compiler may destroy the owner right after the extraction line if the owner isn't used again. *Fix:* tie the pointer to the owner's `Origin` or keep the owner alive with `_ = owner^` after the raw use.

## Chapter Summary

- Every value has one owner and is freed deterministically via **ASAP destruction**—no GC pauses.
- `read` allows shared immutable borrows; `mut` enforces exclusive mutable access.
- **Origins** track borrow provenance at compile time, preventing dangling references and iterator invalidation.
- Use `^` for O(1) ownership transfers and `.copy()` when you intentionally want a deep duplicate.
