---
title: Theory
---

# Theory: A Forge is Git Plus Metadata, Identity, and Jobs

Git itself is a local, content-addressed directed acyclic graph (DAG) paired with mutable named pointers called refs. It has no native concept of a user account, a pull request, a role-based permission boundary, or an asynchronous build job. Every Git hosting platform—whether a single-binary Forgejo instance or a multi-region GitLab cluster—solves the same systems engineering problem: wrapping an immutable object store in four coordinated subsystems.

$$\text{Forge} = \text{Git Object/Ref Store} + \text{Relational Metadata} + \text{Identity \& ACL Engine} + \text{Event-Driven Job Scheduler}$$

## Why Git Alone Cannot Coordinate Teams

Git's wire protocol (`git-upload-pack` and `git-receive-pack`) assumes the caller has already been authenticated and authorized to read or mutate the entire repository. Inside a bare `.git` directory:

- **No user table exists**: Commit `Author` and `Committer` headers are arbitrary unverified strings unless cryptographically signed and checked against an external key directory.
- **No fine-grained ACLs exist**: POSIX filesystem permissions operate at the directory/file level, not on `refs/heads/main` versus `refs/heads/feature/*` or on individual paths inside a tree.
- **No collaboration state machine exists**: Code review threads, approval counts, mergeability checks, and CI commit statuses require mutable, queryable relational state that cannot live efficiently inside Git commits without polluting repository history.

## The Distributed State Consistency Problem

Because a forge stores state across heterogeneous engines—Git packfiles on disk (or via gRPC), relational rows in PostgreSQL, large blobs in S3, and job queues in Redis—it cannot rely on a single ACID transaction across all layers. Every write operation must reconcile at least two stores:

1. **Git-first writes** (`git push`): The client pushes objects and a ref update via `git-receive-pack`. A `pre-receive` hook queries the Identity & ACL Engine over an internal API before allowing the ref update. Once `refs/heads/*` moves, a `post-receive` hook emits an event to the metadata database and job queue.
2. **UI/API-first writes** (clicking "Merge Pull Request"): The application tier validates branch protection rules in PostgreSQL, invokes the Git storage layer to create the merge commit and advance `refs/heads/main`, and then updates the PR state to `merged`.

> [!IMPORTANT]
> Without careful ordering and idempotency keys, a crash between the Git ref update and the database commit produces **split-state**: either the branch advanced on disk while the PR still appears `open` in the UI, or the database marks the PR `merged` while the target branch never moved.

## Event Propagation and the Outbox Pattern

A single `git push` can trigger dozens of downstream side effects: updating open pull requests, recalculating `CODEOWNERS` approvals, dispatching webhooks to external SaaS tools, indexing code for search, and enqueuing CI pipelines. Executing those synchronously inside `post-receive` would block the developer's terminal until every downstream HTTP request timed out.

Production forges decouple the synchronous Git write path from asynchronous fan-out using a transactional **outbox** or durable message queue:

```python
#!/usr/bin/env python3
"""Minimal forge post-receive outbox pattern using SQLite."""

import json
import sqlite3
import sys
import uuid
from datetime import datetime, timezone

DB_PATH = "forge_state.db"


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ref_events (
            id TEXT PRIMARY KEY,
            repo TEXT NOT NULL,
            ref_name TEXT NOT NULL,
            old_sha TEXT NOT NULL,
            new_sha TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_outbox (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            job_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
        )
        """
    )


def record_push(repo: str, old_sha: str, new_sha: str, ref_name: str) -> str:
    event_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(
        {"repo": repo, "ref": ref_name, "old": old_sha, "new": new_sha}
    )

    with sqlite3.connect(DB_PATH) as conn:
        init_db(conn)
        # Atomic local transaction: event + queued jobs commit together
        conn.execute(
            "INSERT INTO ref_events VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, repo, ref_name, old_sha, new_sha, now),
        )
        for job_type in ("update_pull_requests", "dispatch_ci", "send_webhooks"):
            conn.execute(
                "INSERT INTO job_outbox VALUES (?, ?, ?, ?, 'pending')",
                (str(uuid.uuid4()), event_id, job_type, payload),
            )
    return event_id


if __name__ == "__main__":
    # Simulates stdin from Git post-receive: <old-value> <new-value> <ref-name>
    sample_old = "0" * 40
    sample_new = "a1b2c3d4" * 5
    eid = record_push("platform/api", sample_old, sample_new, "refs/heads/main")
    print(f"Recorded push event {eid} with 3 queued outbox jobs.")
```

## Failure Modes in Forge State Coordination

- **Hook-to-API deadlock**: If `pre-receive` calls back into the forge's HTTP API and that API waits on a Git lock held by the same `receive-pack` process, the push hangs until the SSH/HTTP timeout kills it.
- **Webhook storm amplification**: A force-push or automated bot pushing 50 tags in one command can spawn thousands of concurrent outbound webhook deliveries and CI jobs, exhausting database connection pools unless events are coalesced or rate-limited.
- **Stale read replicas**: When the metadata DB uses asynchronous read replicas, a `post-receive` event may reach a worker before the corresponding repository row or PR update is visible on the replica, causing spurious `404 Not Found` errors in CI runners.
