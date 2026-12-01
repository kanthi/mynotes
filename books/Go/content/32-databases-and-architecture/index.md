---
title: Intro
---

# Intro

This part fills four high-value production domains in modern Go backend engineering: **database engineering** (`pgx/v5`, `sqlc`, migrations, SQL job queues, SQLite WAL), **pragmatic Clean/Hexagonal architecture & DDD**, **durable workflow execution (Temporal)**, and **modern real-time/edge protocols** (SSE, HTTP/3 QUIC, WebRTC).

## Architecture Map

```text
Edge / Clients (SSE, WebSockets, HTTP/3 QUIC, WebRTC)
        │
        ▼
Transport Adapters (net/http, gRPC, ConnectRPC)
        │
        ▼
Application & Domain Core (consumer-defined ports, invariants, Value Objects)
        │
        ├──► Synchronous Data (pgx/v5 + sqlc, SQLite WAL)
        └──► Asynchronous / Durable Execution (SKIP LOCKED queues, Temporal)
```

## Chapter Map

| # | Topic | Focus | Chapter |
|---|-------|-------|---------|
| 01 | **PostgreSQL with `pgx/v5` & `sqlc`** | Connection pools, `pgx.Batch`, `CopyFrom`, type-safe generated SQL | [01. PostgreSQL with `pgx/v5` & `sqlc`](01-pgx-and-sqlc.md) |
| 02 | **Migrations, SQL Job Queues & SQLite WAL** | `goose` + `embed.FS`, expand-and-contract, `SKIP LOCKED`, SQLite WAL | [02. Migrations, SQL Job Queues & SQLite WAL](02-migrations-and-sql-queues.md) |
| 03 | **Clean Architecture & Pragmatic DDD** | Hexagonal ports/adapters, package-by-feature, aggregates, `Transactor` | [03. Clean Architecture & Pragmatic DDD](03-clean-architecture-and-ddd.md) |
| 04 | **Durable Workflows with Temporal** | Workflows, activities, deterministic replay, compensations, `testsuite` | [04. Durable Workflows with Temporal](04-durable-workflows-temporal.md) |
| 05 | **Real-Time & Edge Protocols** | Server-Sent Events (SSE), HTTP/3 QUIC (`quic-go`), WebRTC (`pion`) | [05. Real-Time & Edge Protocols](05-realtime-sse-quic-webrtc.md) |
| 06 | **Zero-Downtime Schema Migrations** | Expand-and-Contract, `lock_timeout`, `CREATE INDEX CONCURRENTLY`, keyset backfills | [06. Zero-Downtime Schema Migrations](06-zero-downtime-schema-migrations.md) |
| 07 | **Multi-Tenant Isolation & PostgreSQL RLS** | Pool/Bridge/Silo, `FORCE ROW LEVEL SECURITY`, `SET LOCAL` pooling hygiene | [07. Multi-Tenant Isolation & PostgreSQL RLS](07-multi-tenant-isolation-and-rls.md) |

## Decision Guide: Picking the Right Tool

| Problem | Default Choice | When to Upgrade |
|---------|----------------|-----------------|
| PostgreSQL access | `pgx/v5` + `sqlc` | Add `pgx.Batch` / `CopyFrom` for bulk writes |
| Background jobs | PostgreSQL `SKIP LOCKED` | Upgrade to Temporal for multi-day sagas/approvals, or Kafka/NATS for high-fanout streaming |
| Embedded local state | SQLite in WAL mode (`modernc.org/sqlite`) | Move to PostgreSQL once multi-writer horizontal scaling is required |
| Server → browser streaming | SSE (`text/event-stream`) | Upgrade to WebSockets for bi-directional interactive state, or WebRTC for P2P/media |
| Lossy mobile / edge RPC | HTTP/3 over QUIC (`quic-go`) | Standard HTTP/2 behind an L7 ingress when UDP is blocked on corporate networks |

## Part Checklist

- [ ] Size `pgxpool` connections to match PostgreSQL `max_connections` and pod replica counts.
- [ ] Run schema migrations with expand-and-contract discipline before deploying breaking code.
- [ ] Keep domain packages free of `pgx`, `net/http`, and Temporal SDK types where practical.
- [ ] Test Temporal workflows deterministically using `testsuite.WorkflowTestEnvironment`.
- [ ] Tie every SSE, WebSocket, and QUIC stream lifecycle to `r.Context().Done()` so disconnects never leak goroutines.

## Related Parts

- [Standard Library Tour: `database/sql`](../07-stdlib/993-database-sql-stdlib.md)
- [EventDrivenDev: Transactional Outbox & Sagas](../29-event-driven-dev/10-outbox.md)
- [gRPC and Protobuf](../31-grpc-and-protobuf/index.md)
