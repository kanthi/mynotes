---
title: 'Chapter 4b: Enums, Unions, and Pattern Matching (Mojo 1.3)'
---

# Chapter 4b: Enums, Unions, and Pattern Matching (Mojo 1.3)

Mojo 1.3.0, released on 17 December 2026, closes the most obvious gap left from the 1.0 language: proper **sum types**. Until now, "one of a fixed set of possibilities" had to be modelled with integer constants, optional fields, or a struct plus a tag you maintained by hand — and nothing stopped you reading the wrong field for the tag. The release adds `enum` and `union` declarations with `match`/`case` destructuring, a `guard` statement for early exits, multiple typed `except` clauses, and wider compile-time protection against invalidated references. This chapter covers what to adopt, what to rename, and what is still unstable. It follows [Types, Structs and Traits](04-structs-and-traits.md).

## Enums: a fixed set of named cases

An `enum` declares a type whose value is exactly one of a fixed set of named cases:

```mojo
enum Level(Writable):
    case low
    case high

def describe(level: Level) -> String:
    match level:
        case .low:
            return "low"
        case .high:
            return "high"
```

Two details matter in practice. First, the leading-dot form (`.low`) works wherever the compiler already knows the expected type, including arguments — `describe(.high)` is valid. Second, `match` over an enum is where the safety lives: adding a new case later makes every `match` that does not handle it visible to the compiler, instead of silently falling through a chain of `if` comparisons against constants.

## Unions: cases that carry data

A `union` is a tagged sum type whose cases can each carry their own payload:

```mojo
union Shape(Copyable):
    case empty()
    case rect(Int, Int)

def area(shape: Shape) -> Int:
    match shape:
        case .rect(w, h):
            return w * h
        case .empty():
            return 0
```

The payload is only reachable through the pattern that proves which case you hold, so the classic tagged-struct bug — reading width and height from a value that is actually empty — becomes unrepresentable rather than merely discouraged. Reach for a union when the variants genuinely have different data (a parse result that is either a value or an error with position, a token stream, a configuration that is either a file path or inline text); reach for an enum when the cases are pure labels; keep using a `struct` when all fields are always present.

> [!IMPORTANT]
> What an `enum` or `union` desugars to is explicitly **unstable** in 1.3: the generated traits (such as `__Enum`, `__Union`, and `EnumLike`), the generated members, and the memory layout may all change. Use the declarations and patterns freely, but do not build on the desugared names or assume a layout across releases.

## Two new keywords: rename or backtick

`enum` and `union` are now reserved. A variable, parameter, field, case, keyword argument, free function, or module with either name must be renamed or written with backticks (`` `union` ``); methods are exempt, so `Set.union()` still works. Grep before upgrading — this is the breaking change most likely to bite existing code, ahead of anything semantic.

## Guard statements: keep the happy path unindented

The new `guard` statement exits early when a Boolean condition or a `case` pattern does not hold, and bindings from a successful pattern stay in scope for the rest of the block:

```mojo
def area_or_zero(shape: Shape) -> Int:
    guard case .rect(w, h) = shape else:
        return 0
    return w * h
```

The `else` body must not fall through — it has to return, raise, or otherwise leave — which is what makes the bindings safe to use afterwards. The same form works at compile time as `comptime guard`. Prefer `guard` when the failure path is short and the success path is the point of the function; keep nested `if`/`match` when both branches carry real logic.

## Typed exception handlers

A single `try` block can now carry several typed `except` clauses, with an optional final untyped clause as the fallback:

```mojo
try:
    read_input()
    parse_input()
except IOError as error:
    recover_io(error)
except ParseError as error:
    report_parse_error(error)
except as error:
    report_other_error(error)
```

The first handler whose type accepts the raised error wins. The compiler reports error types nobody handles and warns about unreachable clauses, and heterogeneous raised types are unified to a common type (or `Error`) instead of silently taking the first. This sharpens the error-handling model from [Error Handling](../03-stdlib-and-interop/09-error-handling.md): recovery can now differ by failure kind without catching everything and re-dispatching by hand.

## Interior origins reach the standard library

Many standard-library APIs now return references, spans, and pointers carrying **interior origins** — origins that identify a reference into a container which mutation may invalidate. The canonical case: a reference to `list[index]` is invalidated by `list.append(value)`, because appending may reallocate the buffer and move the items. The compiler now catches use-after-invalidation of this kind across much of the standard library, extending the ownership guarantees from [Ownership and Borrowing](../02-memory-and-generics/05-ownership-and-borrowing.md). Expect some previously accepted code to be rejected; in most cases it was genuinely relying on a reference the container could move.

## Smaller changes worth knowing

- **Lambda type inference:** `sort(list, lambda (a, b): a > b)` — parameter and result types can be inferred from context, and an untyped argument list may drop its parentheses.
- **`Optional[T]` size:** for types such as `String`, `List`, and `Span`, `Optional[T]` is now the size of `T`, so optionality stops costing an extra word in those cases.
- **Compile time:** heavily parameterised code compiles significantly faster; Modular reports 1.75x to 7.34x faster compilation across six MAX models on a 128-vCPU machine, and about 1.21x faster `mojo precompile` of the standard library. Clear stale compilation caches (or point `MODULAR_CACHE_DIR` at an empty directory) when measuring.
- **Breaking changes:** precompiled packages no longer leak names — they expose the same surface as the same packages compiled from source, which can break code that relied on leaked standard-library names. `String.find()` now returns `Optional[Int]`, and legacy closures are removed.
- **Documentation:** a hands-on Tour of Mojo replaces the old Language basics section, and the ownership, debugging, and C-interoperability guides were rewritten or added.

## Upgrading checklist

- Grep for `enum` and `union` used as identifiers; rename or backtick them.
- Rebuild precompiled packages and fix any reliance on leaked names.
- Handle `String.find()` returning `Optional[Int]` and remove legacy closures.
- Fix interior-origin rejections by re-deriving references after container mutation instead of holding them across it.
- Adopt enums/unions where hand-rolled tags exist, but avoid depending on their desugared traits or layout until those stabilise.

## Sources

- Mojo v1.3.0 release notes, 17 December 2026: <https://mojolang.org/releases/v1.3.0/>
- Modular MAX 26.8 / Mojo 1.3 release announcement: <https://github.com/modular/modular/releases>
