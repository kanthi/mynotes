---
title: Intro
---

# Intro

Part 2 covers Blood's core syntax, import-free module paths, pattern matching, refinement types (`where` predicates and `.check` runtime validation), and traits, generics, and core collections.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Values, Types & Control Flow](01-values-types-and-control-flow.md) | No-import dot paths, `@prelude`, mutable-by-default `let`, 24-byte `str`, structs, enums, leading-dot variants, `match`, and `??` / `?` |
| [Refinement Types & Contracts](02-refinement-types-and-contracts.md) | Constraining types with `where self ...`, compile-time literal rejection, runtime `.check`, and fallback-free exhaustive `match` |
| [Traits, Generics & Core Collections](03-traits-generics-and-collections.md) | `@prelude` types, `Copy`/`Eq`/`Ord`/`Show`/`?Discard`/`Shareable`, `Vec`/`Map` ownership rules, and second-class inline closures |
