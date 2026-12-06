---
title: SourceHut Architecture
---

# SourceHut Architecture

SourceHut's infrastructure mirrors its user-facing modularity: a collection of standalone web and daemon processes written primarily in Go (following a multi-year migration from Python/Flask to Go services built on `core.sr.ht`), backed by per-service PostgreSQL databases, Redis caches, and KVM virtualization workers.

## High-Level Topology

```text
                        ┌──────────────────────┐
                        │  Reverse Proxy (TLS) │
                        │   nginx / haproxy    │
                        └──────────┬───────────┘
         ┌─────────────────────────┼─────────────────────────┐
         ▼                         ▼                         ▼
┌─────────────────┐       ┌─────────────────┐       ┌─────────────────┐
│   meta.sr.ht    │       │    git.sr.ht    │       │  lists.sr.ht    │
│  (OAuth2/SSO)   │       │  (gitsrht +     │       │  (listssrht +   │
│                 │       │  gitsrht-shell) │       │   Postfix/LMTP) │
└────────┬────────┘       └────────┬────────┘       └────────┬────────┘
         │                         │                         │
   PostgreSQL                 PostgreSQL +              PostgreSQL +
                              Bare Git Repos            Maildir / mbox
```

Every `*.sr.ht` subdomain routes through a TLS-terminating reverse proxy to its dedicated application server. Services do not share database connections; cross-service calls (such as `builds.sr.ht` checking user quotas or `git.sr.ht` validating SSH keys) happen over signed GraphQL requests authenticated by `meta.sr.ht`.

## Authentication and GraphQL API Layer (`core.sr.ht`)

The shared Go foundation (`core.sr.ht`) provides a uniform HTTP router, HTML template engine, PostgreSQL migration runner, and GraphQL execution layer across services:

1. **Browser SSO**: Logging into `meta.sr.ht` issues a signed session cookie. Visiting `git.sr.ht` or `todo.sr.ht` triggers a standard OAuth2 authorization code exchange against `meta.sr.ht` to establish a local service session.
2. **API & CLI tokens**: `hut` and automation scripts pass a `meta.sr.ht` personal access token (`Authorization: Bearer <token>`), which each service validates via `meta.sr.ht`'s introspection/GraphQL endpoint and caches briefly in Redis.

## `git.sr.ht` SSH and HTTP Git Pipeline

`git.sr.ht` separates web browsing from Git transport:

- **SSH transport (`gitsrht-shell`)**: OpenSSH's `AuthorizedKeysCommand` invokes `gitsrht-keys` (or queries the local/cached key store) to match incoming public keys to a `meta.sr.ht` user. Upon authentication, `sshd` forces execution of `gitsrht-shell`, which checks repository read/write ACLs in PostgreSQL and spawns `git-upload-pack` or `git-receive-pack` against the bare repository on disk.
- **Post-receive hooks**: A successful push triggers an asynchronous webhook dispatcher that notifies `builds.sr.ht` (if `.build.yml` or `.builds/*.yml` is present) and any user-configured GraphQL webhook subscribers.

## `builds.sr.ht` Ephemeral VM Runner Architecture

Unlike container-based CI systems, `builds.sr.ht` isolates every build in a dedicated KVM virtual machine:

1. **Job submission**: A `git.sr.ht` push webhook or `hut builds submit` creates a job record in `builds.sr.ht`'s PostgreSQL queue.
2. **Worker scheduling**: Distributed worker daemons (`buildsrht-worker`) pull jobs from the queue based on architecture (`x86_64`, `aarch64`) and available RAM/CPU capacity.
3. **Copy-on-write VM boot**: The worker boots a QEMU/KVM guest backed by a read-only QCOW2 OS image (for example, `alpine/3.21` or `nixos/24.11`) with an ephemeral copy-on-write overlay disk.
4. **Secret injection and SSH bastion**: Build secrets configured in `builds.sr.ht` are injected securely into the guest environment only for authorized branches/triggers. If interactive debugging is enabled, the worker exposes a temporary SSH proxy keyed to the submitter's `meta.sr.ht` SSH keys.
5. **Teardown**: When tasks finish (or time out), the worker streams final logs back to the control plane, destroys the QEMU process, and deletes the ephemeral overlay disk—guaranteeing zero state leakage between builds.

## `lists.sr.ht` Mail Pipeline

Running a mailing list forge requires tight integration between a standard MTA (such as Postfix) and the web/database layer:

- **Inbound mail**: Postfix receives SMTP messages, verifies SPF/DKIM, and delivers them over LMTP to `listssrht-lmtp`.
- **Thread & patch parsing**: `listssrht-lmtp` parses `Message-ID`, `In-Reply-To`, and `References` headers, detects `[PATCH]` prefixes and unified diffs, stores structured records in PostgreSQL, and appends the raw RFC 5322 message to an `mbox` archive.
- **Outbound delivery**: `listssrht` fans out copies to list subscribers using VERP (Variable Envelope Return Path) bounce handling and DKIM signing so downstream providers like Gmail and Fastmail do not flag mailing list relays as spoofed.

## Operational Failure Modes

| Component | Failure Mode | Impact & Mitigation |
| :--- | :--- | :--- |
| `lists.sr.ht` SMTP | Missing DKIM/DMARC alignment or IP reputation drop | Subscriber mail lands in spam or bounces; configure strict `DKIM` signing, `SPF`, `DMARC`, and `ARC` headers on the outbound MTA |
| `builds.sr.ht` workers | QCOW2 overlay disk I/O contention under heavy parallel builds | Build boot times spike; place ephemeral overlays on local NVMe scratch storage or `tmpfs` rather than network storage |
| `git.sr.ht` SSH | `AuthorizedKeysCommand` latency during `git clone` storms | SSH handshakes time out; cache public key lookups in Redis and tune `sshd` `MaxStartups` |
| Cross-service OAuth2 | `meta.sr.ht` outage or database lock | New logins and uncached bearer token validations fail across all `*.sr.ht` services; run `meta.sr.ht` and its PostgreSQL primary with automated failover |
