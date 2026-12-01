---
title: 'System Design in Go: Capstone Track'
---

# System Design in Go: Capstone Track

These are **design-and-build labs**: each specifies a small system, implementation boundaries, failure cases, and acceptance evidence. They extend the book's runnable beginner projects. Code fragments illustrate core boundaries; they are not complete deployable services.

The topic selection comes from the two contents-page photos in [Harshit Khosla's Go project post](https://x.com/Harry_The_Nerd/status/2121189400965173476). The explanations and exercises here are original Go implementations and design work, rather than summaries of the photographed books or claims about commercial systems' internal architectures.

## Prerequisites and working method

Use Go modules, HTTP handlers, contexts, goroutines, SQL transactions, and table-driven tests from earlier parts of this book. Begin with [requirements, estimates, and scaling](../../18-distributed-infra/150a-system-design-method-and-capacity.md), then choose one project. Use local fixtures, fake providers, and synthetic records; an external account is not required.

Keep each exercise in its own module. Record the actual Go and dependency versions in the module files. A useful layout is `cmd/server`, `internal/domain`, `internal/store`, and `internal/adapters`, plus migrations and deterministic fixtures. Start with one complete request path; avoid creating empty abstractions for every possible service.

For every lab deliver an API contract, data schema, runnable vertical slice, capacity estimate, failure test, and short design record. Mark which state is authoritative, which state can be rebuilt, and when an acknowledgment becomes durable. Run `go test ./...` and `go test -race ./...` for your implementation, then measure one overload or recovery scenario.

## Coverage and placement

The source photos include 28 substantive chapter topics. Existing chapters carry related foundations and projects; the new labs complete the track.

| Topic from the photos | Go book placement |
|-----------------------|-------------------|
| Scaling a service from its first users | [Scaling progression](../../18-distributed-infra/150a-system-design-method-and-capacity.md#scale-from-one-process-to-many) |
| Back-of-the-envelope estimation | [Capacity estimates](../../18-distributed-infra/150a-system-design-method-and-capacity.md#back-of-the-envelope-estimates-with-units) |
| System-design interview framework | [Requirements and design review](../../18-distributed-infra/150a-system-design-method-and-capacity.md#turn-an-interview-prompt-into-an-engineering-contract) |
| Rate limiter | [Local and distributed quotas](../../15-web-development-in-go/282-rate-limiting.md#designing-a-distributed-rate-limiter) |
| Consistent hashing | [Ring and ownership lab](../../18-distributed-infra/150b-consistent-hashing.md) |
| Key-value store | [Existing KV project and distribution extension](../99t-kv-http-store.md#distributed-store-design-extension) |
| Distributed unique IDs | [ID strategies and coordination](../../18-distributed-infra/150c-distributed-id-generation.md) |
| URL shortener | [Existing shortener and durability extension](../99b-url-shortener-api.md#system-design-extension-durable-short-links) |
| Web crawler | [Bounded crawler](01-web-crawler.md) |
| Notification system | [Notification delivery](02-notification-delivery.md) |
| News feed | [Feed and fan-out](03-news-feed.md) |
| Chat system | [Existing chat and multi-instance extension](../99u-websocket-chat.md#system-design-extension-durable-multi-instance-chat) |
| Search autocomplete | [Immutable suggestion index](04-search-autocomplete.md) |
| YouTube-style video service | [Video upload and streaming](06-video-platform.md) |
| Google Drive-style file service | [File synchronization](07-file-sync.md) |
| Proximity service | [Nearby places](08-proximity-service.md) |
| Nearby friends | [Expiring authorized locations](09-nearby-friends.md) |
| Google Maps-style service | [Maps and routing](10-maps-and-routing.md) |
| Distributed message queue | [Broker, partitions, and offsets](../../18-distributed-infra/153b-distributed-message-queue.md) |
| Metrics monitoring and alerting | [Collection-to-alert lab](../../19-observability-sre/168-monitoring-alerting-system-design.md) |
| Ad click event aggregation | [Event-time aggregation](11-click-event-aggregation.md) |
| Hotel reservation system | [Inventory and holds](12-hotel-reservations.md) |
| Distributed email service | [Mailbox and transport](13-distributed-email.md) |
| S3-like object storage | [Object publication and multipart uploads](05-object-storage.md) |
| Real-time gaming leaderboard | [Ranking projection](14-gaming-leaderboard.md) |
| Payment system | [Orchestration and reconciliation](15-payment-system.md) |
| Digital wallet | [Double-entry ledger](16-digital-wallet.md) |
| Stock exchange | [Deterministic matching simulator](17-stock-exchange.md) |
| Food delivery platform (end-to-end capstone) | [Three-sided marketplace, Sagas, dispatch & live tracking](18-food-delivery-platform.md) |
| Enterprise workplace social ("Facebook for Office") | [Multi-tenant org graph, SCIM offboarding, RLS & hybrid ACL feed](19-enterprise-workplace-social.md) |
| Enterprise team messaging & collaboration hub | [Sharded WebSockets, monotonic channel seq, presence & DLP](20-enterprise-realtime-collaboration-hub.md) |
| Multi-tenant SaaS & metered billing control plane | [PostgreSQL RLS, RBAC entitlements, usage rating & HMAC webhooks](21-multi-tenant-saas-control-plane.md) |
| Distributed workflow & job scheduler | [DAG scheduling, worker leases, fencing tokens & DLQ](22-distributed-workflow-scheduler.md) |
| Time-series metrics engine (TSDB) | [WAL, Gorilla delta-of-delta/XOR compression & inverted index](23-timeseries-metrics-engine.md) |
| Real-time collaborative document editor | [RGA sequence CRDTs, Lamport clocks & snapshot compaction](24-realtime-collaborative-editor.md) |

## End-to-End Production Capstones (`18`–`21`)

| # | Capstone | Primary Go & Architecture Focus | Lab |
|---|----------|---------------------------------|-----|
| 18 | **Food Delivery Platform** | Three-sided marketplace state machine, optimistic concurrency, transactional outbox, Redis geo dispatch, SSE/WS tracking | [18. Food Delivery Platform](18-food-delivery-platform.md) |
| 19 | **Enterprise Workplace Social** | Multi-tenant org graph, SCIM 2.0 instant revocation, PostgreSQL RLS, hybrid ACL fan-out | [19. Enterprise Workplace Social](19-enterprise-workplace-social.md) |
| 20 | **Enterprise Collaboration Hub** | Sharded WebSockets, gap-free per-channel sequence numbers, Redis Pub/Sub presence, DLP attachment quarantine | [20. Enterprise Collaboration Hub](20-enterprise-realtime-collaboration-hub.md) |
| 21 | **Multi-Tenant SaaS Control Plane** | Pool/Bridge/Silo isolation with RLS, RBAC entitlements, idempotent metered usage rating, circuit-broken HMAC webhooks | [21. Multi-Tenant SaaS Control Plane](21-multi-tenant-saas-control-plane.md) |

## Suggested progression

Start with the existing shortener, KV store, and chat builds. Then complete hashing, IDs, and the queue lab. For fan-out, work through notifications, feeds, and autocomplete. For large bytes, build object storage before video and file sync. For geospatial work, proceed from proximity to nearby friends to routes. Finish with reservations, payments, the wallet, the matching engine, and the seven production capstones—[Food Delivery Platform](18-food-delivery-platform.md), [Enterprise Workplace Social](19-enterprise-workplace-social.md), [Enterprise Collaboration Hub](20-enterprise-realtime-collaboration-hub.md), [Multi-Tenant SaaS Control Plane](21-multi-tenant-saas-control-plane.md), [Distributed Workflow Scheduler](22-distributed-workflow-scheduler.md), [Time-Series Metrics Engine](23-timeseries-metrics-engine.md), and [Real-Time Collaborative Editor](24-realtime-collaborative-editor.md)—which synthesize multi-tenancy, optimistic concurrency, transactional outbox, geospatial dispatch, real-time streaming, and PCI/compliance boundaries.

Metrics and alerting apply throughout. Record throughput, p99 latency, oldest pending age, and memory under failure rather than treating a diagram as proof that a system scales. When a prototype loses data or duplicates an external effect, describe the precise boundary and the next mechanism needed to change that guarantee.
