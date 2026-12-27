---
title: Intro
---

# Intro

Part 4 covers Blood's signature architectural feature: **typed effects and capabilities** (`needs { ... }`, `fails { ... }`, `service`, `layer`, and `provide { ... }`), which eliminate mocking frameworks, enforce explicit error contracts, and scale to multi-layer backend architectures with compile-time wiring.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Typed Effects: `needs`, `fails`, `service` & `provide`](01-typed-effects-needs-and-fails.md) | Declaring capability and failure rows, defining custom `service` and `layer` implementations, static compile-time wiring, and LIFO teardown |
| [Tutorial: Testing Without Mocks & Fault Injection](02-testing-without-mocks.md) | Step-by-step runnable tutorial swapping `SystemFs` / `MemFs` / `SimFs`, `Clock.Live` / `Clock.Fixed`, and `SimDisk` I/O fault injection |
| [Service Architecture & Layer Composition](03-service-architecture-and-layer-composition.md) | Composing multi-layer dependency graphs, compile-time topological sorting, LIFO teardown, and clean `fails` error boundaries |
