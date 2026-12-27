---
title: Intro
---

# Intro

Part 1 introduces the **Blood** programming language (`anomalyco/blood`), why Anomaly built a new systems language in 2026, how its definition-addressed compiler achieves sub-second incremental checks, how to install and drive the `blood` CLI, and how `package.blood` enforces capability and FFI boundaries.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Why Blood & Store-Backed Architecture](01-why-blood-and-architecture.md) | Core design pillars, Blood vs Rust/Zig/Go, store-backed incremental compilation, benchmarks, and pre-alpha boundaries |
| [Installation, Projects & the Blood CLI](02-installation-and-tooling.md) | Installing on macOS/Linux/Windows, `blood new/check/test/run/build/lint/guide/map/show/profile`, and cache layout |
| [Packages, Workspaces & Capability Grants](03-packages-workspaces-and-capabilities.md) | `package.blood`, `workspace.blood`, `Dep` capability grants, `allow_ffi`, `--frozen` CI builds, and `blood rewrite` migrations |
