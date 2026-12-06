---
title: Theory
---

# Theory: A Single Binary is an Architectural Statement

Compiling an entire Git forge into a single statically linked Go binary is a deliberate architectural trade-off, not merely a packaging convenience. Where multi-service platforms split HTTP routing, background workers, Git RPC storage, caching, and search into independent OS processes or containers, Gitea and Forgejo collapse them into one process address space. That single decision dictates their memory footprint, failure blast radius, deployment topology, and scaling ceiling.

## Process Consolidation vs. Service Decomposition

A Git forge performs five distinct classes of work:

1. **Protocol termination**: Serving Git over HTTPS (smart HTTP) and SSH.
2. **Web and API serving**: Rendering HTML, handling REST/GraphQL calls, and authenticating sessions.
3. **Repository mutation and hooks**: Executing `git receive-pack`, `git upload-pack`, and pre/post-receive hooks.
4. **Asynchronous jobs**: Delivering webhooks, indexing repositories, mirroring remotes, and dispatching CI tasks.
5. **Artifact and state storage**: Persisting metadata, LFS objects, package registries, and Git packfiles.

In a decomposed platform, each class runs in a separate runtime with network or Unix-socket boundaries between them. In Gitea and Forgejo, all five run inside one Go binary (`gitea` or `forgejo`), coordinated by goroutines and channels rather than network RPCs.

```text
+-------------------------------------------------------------------+
|                   Single Go Binary (gitea / forgejo)              |
|                                                                   |
|  +--------------+  +---------------+  +------------------------+  |
|  | HTTP / HTTPS |  | Built-in SSH  |  | Internal Job Queues    |  |
|  | (chi router) |  | (x/crypto/ssh)|  | (channel / leveldb)    |  |
|  +------+-------+  +-------+-------+  +-----------+------------+  |
|         |                  |                      |               |
|         +------------------+----------------------+               |
|                            |                                      |
|                   +--------v---------+                            |
|                   | Service & ORM    |                            |
|                   | Layer (xorm)     |                            |
|                   +--------+---------+                            |
|                            |                                      |
|         +------------------+------------------+                   |
|         |                                     |                   |
|  +------v-------+                    +--------v--------+          |
|  | DB Driver    |                    | os/exec ("git") |          |
|  | SQLite / PG  |                    | Subprocess Pool |          |
|  +--------------+                    +-----------------+          |
+-------------------------------------------------------------------+
```

The immediate consequence is operational minimalism. A production-capable forge starts in under a second and idles at 150–300 MB of RSS memory, compared to several gigabytes for Ruby/JVM-based multi-process stacks.

## Embedded Subsystems and Progressive Externalization

A single binary ships with embedded defaults for every external dependency, allowing zero-dependency operation while permitting progressive externalization as load grows:

| Subsystem | Embedded Default | Externalized Production Option | Trigger to Externalize |
| :--- | :--- | :--- | :--- |
| Relational DB | SQLite (in-process CGO/modernc) | PostgreSQL / MySQL | Concurrent writes, HA, >50 active users |
| SSH Server | Go `golang.org/x/crypto/ssh` | OpenSSH + `AuthorizedKeysCommand` | Existing bastion policy, FIPS compliance |
| Cache & Sessions | In-memory Go map | Redis / Valkey | Multi-instance or zero-downtime restarts |
| Task Queue | In-memory channel / LevelDB | Redis | Persistent queues across restarts |
| Blob / LFS / Packages | Local POSIX filesystem | S3-compatible object storage | Multi-node stateless compute, backup hygiene |
| Code Search | Bleve (embedded Go index) | Elasticsearch / Meilisearch | Large monorepos, high query concurrency |

> [!NOTE]
> Even when every external option is enabled, Git repository storage itself remains POSIX filesystem-bound. Neither Gitea nor Forgejo implements a network Git RPC daemon like GitLab's Gitaly; multi-node active-active deployments require shared POSIX storage (NFSv4/EFS/CephFS) with the locking caveats that entails.

## The `os/exec` Boundary for Git Operations

Although Go libraries like `go-git` exist, Gitea and Forgejo delegate heavy repository operations—cloning, packing, `receive-pack`, `upload-pack`, diff generation, and garbage collection—to the system `git` binary via `os/exec`.

This design avoids reimplementing Git's packfile negotiation, delta compression, and protocol v2 state machines in Go, while inheriting upstream Git performance improvements (such as multi-pack-index and bitmap indexes). However, it introduces a fork-and-exec boundary inside the single binary:

- **Process fan-out**: Every concurrent `git clone` or `git push` spawns a `git` child process (and its `git-upload-pack` or `git-receive-pack` helper).
- **Hook round-trips**: When a push completes, `git` invokes a shell hook (`pre-receive`, `update`, `post-receive`) that executes `gitea hook` (a subcommand of the same binary), which calls back into the running server over a local Unix socket or HTTP API to check branch protection and trigger webhooks.

## Failure Modes of Single-Process Coupling

Collapsing all subsystems into one address space changes how failures propagate:

1. **Shared OOM Blast Radius**: A memory spike in an in-process Bleve full-text index rebuild or a massive archive download (`.tar.gz` generation) can trigger the Linux OOM killer against the entire PID, terminating active SSH Git pushes and web requests simultaneously.
2. **SQLite Write-Lock Contention**: Under the embedded SQLite default, concurrent webhook deliveries, CI status updates, and web requests compete for a single writer lock (`SQLITE_BUSY`), causing request timeouts even when CPU utilization is low.
3. **Subprocess Exhaustion**: Unbounded concurrent `git-upload-pack` processes from misconfigured CI runners can exhaust host memory or `RLIMIT_NPROC` before the HTTP layer rejects new connections.

## Practical Verification: Inspecting Subsystem Boundaries

On a running Forgejo or Gitea host, you can verify which subsystems are embedded versus externalized and bound the Git subprocess layer in `app.ini`:

```ini
[database]
DB_TYPE = postgres
HOST = 127.0.0.1:5432
NAME = forgejo
USER = forgejo

[server]
START_SSH_SERVER = true
SSH_PORT = 2222
LFS_START_SERVER = true

[queue]
TYPE = level

[git.timeout]
DEFAULT = 360
MIGRATE = 600
MIRROR = 300
CLONE = 300
PULL = 300
GC = 60
```

To observe the live process footprint and active `git` child processes on Linux:

```bash
# Inspect RSS memory and open file descriptors of the single binary
pid=$(pgrep -x 'forgejo|gitea' | head -n1)
ps -p "$pid" -o pid,ppid,rss,vsz,nlwp,cmd
ls -1 "/proc/$pid/fd" | wc -l

# Watch transient git subprocesses spawned during clone/push bursts
ps --ppid "$pid" -o pid,stat,rss,etime,args
```

> [!TIP]
> Always set explicit `[git.timeout]` values and run `forgejo doctor check` (or `gitea doctor check`) after changing `app.ini` to validate database connectivity, repository hook integrity, and permissions before restarting the service.
