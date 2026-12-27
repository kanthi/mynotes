---
title: Intro
---

# Intro

Part 5 covers Blood's **structured concurrency** model, **built-in verification** (`std.Tape` property shrinking, `pkg/verify` finite-state model checking, `@budget` performance gates), and full **deterministic simulation testing** combining virtual-time fibers, simulated disks, and linearizability checks.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Structured Concurrency & Deterministic Simulation](01-structured-concurrency.md) | `scope`, `fork`, `all`, `race`, `race_ok`, `with_timeout`, `PoolTasks` vs `Tasks.Deterministic`, `Mutex` with fallible closures |
| [Property Testing, Model Checking & `@budget`](02-property-testing-and-model-checking.md) | `std.Tape` property tests, shrinking, `--replay` / `--trace` tokens, `pkg/verify` Airlock model checking, and `@budget` allocation gates |
| [Deterministic Simulation & Linearizability](03-deterministic-simulation-and-linearizability.md) | Combining `Tasks.Deterministic`, `Clock.Fixed`, `SimDisk`/`SimFs`, `http.Call.Loopback`, `conform`, `linearizable`, and `verify.breaks` mutation testing |
