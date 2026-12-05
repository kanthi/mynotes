---
title: 'Chapter 9: Error Handling and Resource Management'
---

# Chapter 9: Error Handling and Resource Management

High-performance systems cannot afford C++-style zero-cost-until-thrown stack unwinding tables or Python's heap-allocated exception tracebacks on hot paths. Mojo uses **Pythonic `try`/`except`/`raise` syntax** compiled down to **deterministic value-based error returns**—giving you ergonomic error handling with predictable machine code.

## Errors as Values, Not Exceptions

When a Mojo function is declared with `raises`, the compiler lowers it to an implicit alternate return slot (similar to Swift's `throws` or Rust's `Result<T, E>`). There is no runtime stack-unwinder table and no hidden heap exception hierarchy.

Functions **without** `raises` are guaranteed at compile time never to fail—allowing callers and the optimizer to skip error-check branches entirely.

## `try`-`except` Blocks and Propagation

A raising function must either handle errors locally with `try`/`except` or declare `raises` in its own signature to propagate them to its caller:

```mojo
fn parse_port(raw: String) raises -> Int:
    var port = Int(raw)
    if port < 1 or port > 65535:
        raise Error("port out of range: " + raw)
    return port

def load_config(raw_port: String) -> Int:
    try:
        return parse_port(raw_port)
    except err:
        print("falling back to default port 8080 due to:", err)
        return 8080

def main():
    print("valid  :", load_config("443"))
    print("invalid:", load_config("99999"))
```

## Custom Typed Errors

For library boundaries where callers need structured error handling rather than string matching, Mojo supports **typed `raises`** (`raises MyError`) with custom error structs:

```mojo
struct ParseError(Copyable, Movable, Writable):
    var line: Int
    var message: String

    fn __init__(out self, line: Int, message: String):
        self.line = line
        self.message = message

    fn write_to[W: Writer](self, mut writer: W):
        writer.write("line ", self.line, ": ", self.message)

fn parse_record(line_no: Int, text: String) raises ParseError -> Float64:
    if len(text) == 0:
        raise ParseError(line_no, "empty record")
    try:
        return Float64(text)
    except:
        raise ParseError(line_no, "invalid float: " + text)

def main():
    try:
        print(parse_record(12, "not-a-number"))
    except err:
        print("structured failure ->", err)
```

Typed errors avoid heap-allocating `Error` strings on expected failure paths and let callers inspect fields (`err.line`) directly.

## Context Managers and Resource Guards

Just like Python's `with` statement, any Mojo struct implementing `__enter__` and `__exit__` can act as a deterministic **context manager**—ideal for file handles, locks, GPU streams, and timing scopes:

```mojo
from time import perf_counter_ns

struct ScopedTimer:
    var label: String
    var start_ns: UInt

    fn __init__(out self, label: String):
        self.label = label
        self.start_ns = 0

    fn __enter__(mut self):
        self.start_ns = perf_counter_ns()

    fn __exit__(mut self):
        var elapsed_us = Float64(perf_counter_ns() - self.start_ns) / 1000.0
        print(self.label, "took", elapsed_us, "us")

def main():
    with ScopedTimer("sum-loop"):
        var total = 0
        for i in range(100_000):
            total += i
        print("total:", total)
```

Even if an error is raised inside the `with` block, Mojo guarantees `__exit__` runs before the error propagates outward.

## Error Handling Patterns in Practice

1. **Keep hot inner loops non-raising:** Validate dimensions, bounds, and inputs *once* at the outer boundary (`raises`), then pass validated slices/spans into non-raising `fn` kernels.
2. **Prefer `Optional[T]` for normal absence:** Missing cache entries or optional CLI flags are not exceptional—return `Optional[T]` instead of raising.
3. **Always pair raw allocations with RAII or `with` guards:** Never rely on manual cleanup lines after a `raises` call; put cleanup in `__del__` or `__exit__`.

## Chapter Summary

- Mojo compiles `raises` and `try`/`except` into fast, value-based error returns rather than heavyweight stack-unwinding exceptions.
- Custom typed errors (`raises MyError`) enable structured, zero-allocation error propagation across library boundaries.
- Context managers (`__enter__` / `__exit__`) and ASAP destructors (`__del__`) guarantee deterministic cleanup on both normal and error paths.
