---
title: Intro
---

# Live Projects & Practice Labs

Reading language syntax is only half of mastering Blood. Just like the Go curriculum's project tracks—UNIX CLI clones, concurrent network services, crash-safe storage, and verified APIs—this part gives you **eight complete, runnable projects** plus a **25-exercise progressive workout**.

## CLI & UNIX Utility Track

1. [Project 1: Zero-Copy Log Scanner CLI](01-project-log-scanner-cli.md) — `cli.Command`, `view str`, `@budget`, `std.sys.Fs`, and `std.sys.MemFs`.
2. [Project 4: `bgrep` & `bwc` UNIX CLI Clones](04-project-blood-grep-and-wc-cli.md) — Zero-allocation line/word/byte counting and substring search tested in-memory.

## Web, Network & Concurrent Services Track

3. [Project 2: Verified Task API Server](02-project-verified-task-api.md) — `@derive(http.Api, sql.Row)`, refinement types, `sql.sqlite.Memory`, `http.Call.Loopback`, and linearizability checks.
4. [Project 5: Concurrent Site & Health Checker](05-project-concurrent-site-checker.md) — Bounded worker `scope`, `with_timeout` deadlines, and deterministic `Tasks.Deterministic` tests.
5. [Project 6: Crash-Safe KV HTTP Store with WAL](06-project-kv-http-store-with-wal.md) — Linear file descriptors, framed WAL, `std.sim.SimDisk` power-loss recovery, and HTTP API.
6. [Project 7: Mini Job Runner & Retry Scheduler](07-project-mini-job-runner-and-scheduler.md) — Retries, dead-letter tracking, `SingleFlight` deduplication, and `std.sys.Clock.Fixed`.
7. [Project 8: URL Shortener API](08-project-url-shortener-api.md) — Refinement-typed slugs, SQLite persistence, rate limiting, and loopback integration tests.
8. [Project 9: Concurrent HTTP Load Tester](09-project-http-load-tester.md) — `@derive(std.SoA)` latency samples, p50/p95/p99 quantiles, and `@budget` reporting.

## Practice Workout

9. [Blood Workout: 25 Progressive Exercises](03-blood-workout-exercises.md) — Five difficulty tiers from ownership and `view` slices to `layer` composition, structured concurrency, and model checking.
