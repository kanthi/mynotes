---
title: Intro
---

# Systems Programming & Networking

Systems software lives or dies on resource discipline, framing correctness, timeout propagation, and crash recovery. Blood's linear handles (`std.os.Fd`, `DirFd`), zero-copy `view` buffers, structured `scope` lifecycles, and deterministic simulation layers (`std.sim.SimDisk`, `std.sys.SimFs`, `http.Call.Loopback`) turn traditionally flaky systems code into fast, repeatable tests.

## Chapters in This Part

1. [File Descriptors, Safe I/O & Write-Ahead Logs](01-file-descriptors-safe-io-and-wal.md) — Linear `std.os.Fd` / `DirFd` handles, atomic writes, framed WAL records, and torn-write recovery under `std.sim.SimDisk`.
2. [TCP, UDP & Custom Wire Protocols](02-tcp-udp-and-custom-wire-protocols.md) — Length-prefixed binary framing, zero-copy `view` decoding, per-connection `scope` tasks, and protocol roundtrip property tests.
3. [HTTP Resilience, Middleware & Reverse Proxies](03-http-resilience-middleware-and-proxies.md) — `SingleFlight` request coalescing, `with_timeout` deadlines, hedged `race_ok` upstreams, and loopback proxy testing.
4. [Processes, Signals & Worker Supervisors](04-processes-signals-and-supervisors.md) — Graceful shutdown, restart budgets, and structured supervision trees that never leak orphan tasks.
