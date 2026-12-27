---
title: Intro
---

# Intro

Part 3 explains how Blood achieves zero-GC, zero-hidden-RC memory safety without Rust's `'a` lifetime annotations, how call-site `mut` and `move` work, how true `linear` types pair with `defer` and `std.mem.Arena`, and how Blood's 24-byte memory layout and `std.SoA` enable zero-copy performance.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Ownership Without Lifetimes](01-ownership-without-lifetimes.md) | Single-writer / multiple-readers, call-site `mut` & `move`, origin-inferred `view T` and `from { a, b }`, second-class closures, and the Clone Ladder |
| [Linear Types, `defer` & Arenas](02-linear-types-defer-and-arenas.md) | True linear types (`linear struct`, `?Discard`), `std.os.Fd` / `Task` / `Channel` / `Shared`, `defer` & `errdefer` unwinding, and scoped `std.mem.Arena` |
| [Memory Layout & Zero-Copy Patterns](03-memory-layout-and-zero-copy-patterns.md) | 24-byte `str` SSO and `buf<T>`, `std.SoA` columnar layouts, `std.text.into_bytes`, and the `blood guide traps` checklist |
