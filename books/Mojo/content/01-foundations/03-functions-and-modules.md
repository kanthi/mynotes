---
title: 'Chapter 3: Functions and Modules'
---

# Chapter 3: Functions and Modules

Functions are the primary unit of abstraction and optimization in Mojo. Unlike Python, where every argument is a reference-counted object pointer, Mojo lets you declare exact ownership and mutability contracts at function boundaries—giving the compiler full visibility for inlining and zero-copy calls.

## Defining and Calling Functions

Mojo supports both `def` and `fn`:

- **`def`** is the everyday default in Mojo 1.0+: supports type inference, optional `raises`, and familiar Python ergonomics while still compiling to native code.
- **`fn`** enforces stricter contracts: explicit argument types, non-raising by default unless marked `raises`, and immutable (`read`) arguments by default—ideal for library APIs and performance-critical kernels.

```mojo
fn add(a: Int, b: Int) -> Int:
    return a + b

def greet(name: String, excited: Bool = False) -> String:
    if excited:
        return "Hello, " + name + "!"
    return "Hello, " + name

def main():
    print(add(19, 23))
    print(greet("Mojo", excited=True))
```

## Parameters, Arguments and Return Values

Mojo distinguishes **compile-time parameters** in square brackets `[...]` from **runtime arguments** in parentheses `(...)`:

```mojo
fn scale[factor: Int](value: Int) -> Int:
    return value * factor

def main():
    print(scale[8](5))  # factor=8 is folded at compile time
```

Return values are moved back to the caller with zero unnecessary copies (named return value optimization / guaranteed move elision).

## Argument Conventions: Borrowed, Mutable and Owned

![Mojo Argument Conventions: read, mut, and var](../../images/diagram-mojo-argument-conventions.svg)

Every function argument in Mojo follows one of three conventions (with modern 1.0+ keywords and their legacy preview equivalents):

| Modern Keyword | Legacy Preview Name | Semantics | Use When |
|---|---|---|---|
| `read` (default) | `borrowed` | Immutable reference; zero copy; caller retains ownership | Reading inputs, inspecting collections |
| `mut` | `inout` | Exclusive mutable reference; modifies caller's value in place | Updating state, appending to buffers |
| `var` | `owned` | Function receives an independent owned value | Consuming, storing, or transforming a value |

```mojo
fn sum_list(read items: List[Int]) -> Int:
    var total = 0
    for i in range(len(items)):
        total += items[i]
    return total

fn double_in_place(mut items: List[Int]):
    for i in range(len(items)):
        items[i] *= 2

fn consume_and_tag(var label: String) -> String:
    label += " [processed]"
    return label^

def main():
    var nums = [1, 2, 3, 4]
    double_in_place(nums)
    print("sum:", sum_list(nums))

    var msg = String("batch-01")
    var out = consume_and_tag(msg^)  # '^' transfers ownership with zero copy
    print(out)
```

## Modules, Packages and Imports

Every `.mojo` file is a **module**. A directory containing an `__init__.mojo` file is a **package**:

```text
analytics/
├── __init__.mojo       # Re-exports public API
├── stats.mojo          # Statistical functions
└── io_helpers.mojo     # CSV / binary readers
```

Import symbols explicitly to keep dependencies clear and compile times fast:

```mojo
from analytics.stats import mean, variance
from math import sqrt
```

## Organizing Larger Projects

As a Mojo codebase grows beyond a single script:

1. **Separate library packages from entry points:** Keep reusable logic under `src/<pkg>/` and thin CLI/service entry points under `cmd/` or `main.mojo`.
2. **Re-export stable APIs in `__init__.mojo`:** Callers import `from mypkg import Processor` instead of deep internal file paths.
3. **Compile reusable libraries as `.mojopkg`:** `pixi run mojo package src/mypkg -o dist/mypkg.mojopkg` bundles a package for reuse across projects.

## Chapter Summary

- Use `fn` for strict, non-raising, zero-overhead interfaces and `def` for ergonomic application code.
- Square brackets `[...]` carry compile-time parameters; parentheses `(...)` carry runtime arguments.
- Default to `read` (borrowed) arguments, use `mut` for in-place mutation, and use `var` with the transfer operator `^` when taking ownership.
- Structure larger codebases into `__init__.mojo` packages with clean re-exports.
