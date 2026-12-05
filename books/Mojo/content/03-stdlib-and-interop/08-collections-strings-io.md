---
title: 'Chapter 8: Collections, Strings and Data Handling'
---

# Chapter 8: Collections, Strings and Data Handling

Mojo's standard library provides familiar Pythonic collection APIs—`List`, `Dict`, `Set`, `Optional`, `String`, and `Path`—backed by contiguous, unboxed native memory with deterministic ownership.

## `List`: Dynamic Arrays in Mojo

`List[T]` is a contiguous, growable heap array (like Rust's `Vec<T>` or C++'s `std::vector<T>`). Unlike Python's `list`, every element of `List[Float64]` is stored inline as raw 8-byte floats with zero pointer chasing:

```mojo
def main():
    var scores = List[Float64](capacity=8)
    scores.append(91.5)
    scores.append(88.0)
    scores.append(95.25)

    var total: Float64 = 0.0
    for i in range(len(scores)):
        total += scores[i]
    print("len:", len(scores), "avg:", total / Float64(len(scores)))
```

Pre-allocating with `capacity=N` when you know the approximate size avoids repeated heap reallocations and copies.

## `Dict` and `Set`: Hash-Based Collections

`Dict[K, V]` and `Set[K]` require keys to conform to `KeyElement` (`Hashable`, `EqualityComparable`, `Copyable`, `Movable`):

```mojo
from collections import Dict, Set

def main() raises:
    var counts = Dict[String, Int]()
    var tokens = ["mojo", "mlir", "mojo", "simd", "gpu", "mojo"]

    for i in range(len(tokens)):
        var tok = tokens[i]
        counts[tok] = counts.get(tok, 0) + 1

    print("mojo count:", counts["mojo"])

    var unique = Set[String]("cpu", "gpu", "tpu", "gpu")
    print("unique targets:", len(unique))
```

Indexing `counts["missing"]` raises a `KeyError`; use `counts.get(key, default)` or `counts.find(key)` (returning `Optional[V]`) for non-raising lookups.

## `Optional` and Error-Aware Data

Mojo eliminates null-pointer surprises by representing potentially absent values explicitly with `Optional[T]`:

```mojo
from collections import Optional

fn find_first_negative(items: List[Int]) -> Optional[Int]:
    for i in range(len(items)):
        if items[i] < 0:
            return items[i]
    return None

def main():
    var res = find_first_negative([3, 7, -4, 9])
    if res:
        print("found:", res.value())
    else:
        print("all non-negative")
```

## Strings and Text Processing

Mojo's `String` is an owned, mutable UTF-8 byte sequence, while `StringSlice` provides zero-copy borrowed views into existing strings or static literals:

```mojo
def main():
    var line = String("sensor_01,42.7,ok")
    var parts = line.split(",")
    print("device:", parts[0], "reading:", parts[1], "status:", parts[2])

    var cleaned = String("  mojo-1.2  ").strip()
    print("cleaned:", cleaned, "starts with mojo:", cleaned.startswith("mojo"))
```

When parsing large logs or CSV files, prefer slicing (`StringSlice`) and pre-allocated buffers over repeatedly concatenating strings with `+` inside loops.

## File I/O and Path Handling

Mojo supports Python-style `open()` with `with` context managers and `pathlib.Path` for clean cross-platform filesystem handling:

```mojo
from pathlib import Path

def main() raises:
    var path = Path("/tmp/mojo_demo.txt")
    path.write_text("line 1: hello mojo\nline 2: zero-gc io\n")

    var content = path.read_text()
    print("bytes read:", len(content))

    with open(path, "r") as f:
        var data = f.read()
        print(data)
```

## Chapter Summary

- `List[T]` stores elements contiguously without Python object boxing; pre-size with `capacity=` on hot paths.
- `Dict[K, V]` and `Set[K]` provide typed hash tables; prefer `.get()` or `Optional` when absence is normal.
- `Optional[T]` makes missing values explicit and type-checked instead of allowing null dereferences.
- Combine `StringSlice` for zero-copy text parsing with `pathlib.Path` and `with open(...)` for deterministic file cleanup.
