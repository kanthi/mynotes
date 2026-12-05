---
title: 'Chapter 4: Types, Structs and Traits'
---

# Chapter 4: Types, Structs and Traits

In Python, classes are dynamic dictionaries on the heap—flexible, but expensive in memory layout and indirection. Mojo replaces dynamic class hierarchies with **structs** (flat, statically laid-out value types) and **traits** (compile-time behavioral contracts).

## Structs: Mojo’s Primary Abstraction

A `struct` defines a fixed set of typed fields packed contiguously in memory. The compiler knows the exact byte size and alignment of every struct at compile time, enabling stack allocation, register promotion, and cache-friendly arrays of structs.

```mojo
struct Vec2(Copyable, Movable, Stringable):
    var x: Float64
    var y: Float64

    fn __init__(out self, x: Float64, y: Float64):
        self.x = x
        self.y = y

    fn norm_sq(self) -> Float64:
        return self.x * self.x + self.y * self.y

    fn scale(mut self, factor: Float64):
        self.x *= factor
        self.y *= factor

    fn __str__(self) -> String:
        return "Vec2(" + String(self.x) + ", " + String(self.y) + ")"
```

## Methods and Behavior on Structs

Notice how `self` uses the exact same argument conventions from Chapter 3:

- **`out self`** in `__init__`: initializes uninitialized memory in place (no hidden allocation).
- **`self`** (defaults to `read self`): read-only method; safe on immutable references.
- **`mut self`**: mutates the struct's fields in place.
- **`deinit self`** in `__del__`: runs deterministically when the value's lifetime ends.

For standard value types, you can also implement lifecycle dunder methods (`__copyinit__`, `__moveinit__`, `__del__`) or conform to `Copyable` / `Movable` / `ImplicitlyCopyable` so the compiler synthesizes trivial field-wise copies and moves automatically.

## Traits: Contracts for Polymorphism

A **trait** specifies a set of methods (and associated requirements) that any conforming struct must implement—similar to Rust traits or Swift protocols, resolved statically at compile time with zero virtual-table overhead:

```mojo
trait Measurable:
    fn area(self) -> Float64:
        ...

struct Rect(Measurable):
    var width: Float64
    var height: Float64

    fn __init__(out self, width: Float64, height: Float64):
        self.width = width
        self.height = height

    fn area(self) -> Float64:
        return self.width * self.height

struct Circle(Measurable):
    var radius: Float64

    fn __init__(out self, radius: Float64):
        self.radius = radius

    fn area(self) -> Float64:
        return 3.141592653589793 * self.radius * self.radius

fn print_area[T: Measurable](shape: T):
    print("area =", shape.area())

def main():
    var r = Rect(4.0, 5.0)
    var c = Circle(3.0)
    print_area(r)
    print_area(c)
```

## Trait Conformance and Requirements

Mojo's standard library builds core language ergonomics on composable traits:

| Trait | Required Method(s) | Enables |
|---|---|---|
| `Copyable` | `__copyinit__` | Explicit `.copy()` duplication |
| `Movable` | `__moveinit__` | Ownership transfer with `^` |
| `Stringable` / `Writable` | `__str__` / `write_to` | `String(x)` and `print(x)` |
| `EqualityComparable` | `__eq__`, `__ne__` | `==` and `!=` operators |
| `Hashable` | `__hash__` | Use as keys in `Dict` and `Set` |

Traits can inherit from other traits (`trait Comparable(EqualityComparable): ...`) and provide default method implementations that conforming structs may override.

## From Python Classes to Mojo Structs and Traits

| Python Pattern | Mojo Equivalent | Why Mojo Does It Differently |
|---|---|---|
| `class Base:` + inheritance | `trait Contract:` + `struct Impl(Contract):` | Composition + static dispatch avoids vtable indirection |
| Dynamic `self.extra = 1` | Fixed `var` fields in `struct` | Contiguous memory layout enables SIMD and zero-copy structs |
| `__init__(self, ...)` | `fn __init__(out self, ...)` | Direct in-place initialization on stack or inside containers |
| Duck typing at runtime | Trait bounds `[T: Writable]` | Errors caught at compile time with full inlining |

## Chapter Summary

- Structs are statically laid-out value types—no hidden heap boxing or per-instance attribute dicts.
- Method receivers (`out self`, `self`, `mut self`, `deinit self`) make initialization, mutation, and destruction explicit.
- Traits define compile-time polymorphic contracts without runtime virtual dispatch overhead.
- Favor small structs composed with traits over deep object-oriented inheritance trees.
