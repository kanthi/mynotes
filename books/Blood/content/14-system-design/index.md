---
title: Intro
---

# System Design in Blood

In most system design guides, architecture stops at whiteboard boxes and back-of-the-envelope QPS math. Blood lets you turn those boxes directly into **typed `service` contracts**, **zero-alloc `@budget` data paths**, **linear transaction handles (`?Discard`)**, and **deterministic `pkg/verify` simulations** that prove invariants—like conservation of money, burst bounds, and partition recovery—before a single packet hits production.

## Case Studies in This Track

1. [Distributed Rate Limiter](01-distributed-rate-limiter.md) — Multi-tier sliding-window & token-bucket gateway with `SingleFlight` quota sync, `std.sys.Clock.Fixed`, and burst-bound verification.
2. [Politeness-Aware Web Crawler](02-politeness-aware-web-crawler.md) — Frontier scheduler, Bloom deduplication, per-host politeness gates, and bounded worker `scope` fetchers.
3. [Notification Delivery Pipeline](03-notification-delivery-pipeline.md) — Transactional SQLite outbox, multi-channel fan-out, idempotency keys, and dead-letter retry scheduling.
4. [Double-Entry Payment Ledger](04-double-entry-payment-ledger.md) — Refinement-typed positive amounts, linear `Tx` handles, idempotent transfers, and `pkg/verify` conservation-of-money + linearizability checks.
5. [Real-Time Time-Series Metrics Ingestor](05-realtime-metrics-ingestor.md) — `@derive(std.SoA)` columnar batches, fixed-capacity ring buffers, `@budget(max_heap_allocs: 0)` ingestion, and `SimDisk` WAL durability.
6. [Multi-Tenant Job Control Plane](06-multi-tenant-job-control-plane.md) — Fair-queued tenant quotas, consistent-hashed worker shards, lease expiry on `Clock.Fixed`, and failover simulation.
