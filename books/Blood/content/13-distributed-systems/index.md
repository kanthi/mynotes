---
title: Intro
---

# Distributed Systems & Simulation

Distributed bugs—split-brain leaders, retry storms, stale idempotency keys, and broken circuit breakers—are notoriously hard to catch with conventional integration tests because real networks and wall clocks are non-deterministic. Blood's `std.sys.Clock.Fixed`, `std.tasks.Tasks.Deterministic`, `sql.sqlite.Memory`, and `pkg/verify` let you build distributed primitives and verify their safety and liveness on a single thread in milliseconds.

## Chapters in This Part

1. [Rate Limiting, Circuit Breakers & Retries](01-rate-limiting-circuit-breakers-and-retries.md) — Token-bucket limiters driven by `std.sys.Clock`, circuit-breaker state machines, and `pkg/verify` transition checks.
2. [Consistent Hashing & Idempotency Keys](02-consistent-hashing-and-idempotency.md) — Virtual-node hash rings for minimal key movement and SQLite-backed idempotency stores tested with `sql.sqlite.Memory`.
3. [Replicated Log & Consensus Simulation](03-replicated-log-and-consensus-sim.md) — Deterministic 3-node cluster simulation with network partitions, message drops, and `pkg/verify` safety and liveness oracles.
