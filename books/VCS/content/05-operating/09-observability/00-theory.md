---
title: Theory
---

# Theory: If You Cannot See Ref Movement, You Cannot Audit

Git's object database is content-addressed and append-only, but its references—branches, tags, and server-side pull-request refs—are mutable pointers. That distinction defines the boundary between integrity and auditability. A commit object's SHA-1 or SHA-256 hash proves that its tree and parent pointers have not been altered since creation, yet it reveals nothing about when `refs/heads/main` moved, which authenticated user moved it, or whether `refs/tags/v2.4.0` was silently repointed to a different commit.

If you cannot observe reference movement at the moment it occurs, you cannot reconstruct how code reached production.

## Why Native Git Metadata Is Not an Audit Trail

Relying on commit history or local Git reflogs for security and compliance fails for three structural reasons:

1. **Committer and author fields are unverified strings**: Any client can run `git commit --amend --author="Alice <alice@example.com>"` and push the commit. Unless the server verifies cryptographic signatures (SSH or GPG) against an identity directory *and* binds the push session to an authenticated principal, `git log` cannot prove authorship.
2. **History rewrites erase causal lineage**: A `git push --force` replaces `refs/heads/main` with a new DAG tip. The previous tip becomes unreachable and is eventually garbage-collected. Without an external record of `(old_oid, new_oid)`, the overwritten commits vanish.
3. **Files-backend reflogs disappear on deletion**: In Git's traditional `files` ref backend, deleting a branch (`git push origin :feature-x`) deletes `.git/logs/refs/heads/feature-x` along with the ref. Even with Git 2.45+ `reftable` support, server-side reflogs are local to a single storage node, lack platform-level RBAC context, and expire under `gc.reflogExpire`.

## The Three Observability Planes

Complete VCS observability correlates events across three distinct planes:

| Plane | Primary Signal | What It Proves |
| :--- | :--- | :--- |
| **1. Transport & Protocol** | `sshd` auth logs, HTTPS reverse-proxy logs, `GIT_TRACE2_EVENT` | Which IP, TLS client, or SSH key initiated a session and how `upload-pack` / `receive-pack` behaved |
| **2. Ref-Mutation & DAG** | `pre-receive` / `post-receive` hook events, `reftable` logs | Exact `old_oid -> new_oid` transitions per `refname`, including force-pushes and tag overwrites |
| **3. Control Plane** | Platform audit stream (API, UI, webhooks, RBAC) | Who approved a PR, disabled branch protection, added a deploy key, or minted a Personal Access Token |

```text
Client (git push)
  │
  ├─► [Plane 1: Transport]  sshd / NGINX logs authenticated key_id + trace_id
  │
  ├─► [Plane 2: Ref Engine] receive-pack hook logs (ref, old_oid, new_oid, key_id)
  │
  └─► [Plane 3: Control]    Platform records branch-protection evaluation & webhook dispatch
```

Correlating these three planes turns an opaque incident ("bad code deployed") into a deterministic timeline: which authenticated identity pushed which commit, whether branch protection was bypassed beforehand, and which CI pipeline consumed the resulting ref.

## Observing Force-Pushes and Tag Mutations

At the Git protocol layer, every reference update is a tuple `(old_oid, new_oid, refname)`. Classifying the mutation requires checking reachability in the DAG:

```bash
#!/usr/bin/env bash
# Classify ref updates inside a server-side pre-receive or post-receive hook
while read -r old_oid new_oid refname; do
  zero="0000000000000000000000000000000000000000"
  if [[ "${old_oid}" == "${zero}" ]]; then
    action="create"
  elif [[ "${new_oid}" == "${zero}" ]]; then
    action="delete"
  elif git merge-base --is-ancestor "${old_oid}" "${new_oid}" 2>/dev/null; then
    action="fast-forward"
  else
    action="non-fast-forward"
  fi
  printf '{"ref":"%s","action":"%s","old":"%s","new":"%s"}\n' \
    "${refname}" "${action}" "${old_oid}" "${new_oid}"
done
```

A `non-fast-forward` update on a branch or any `delete`/`non-fast-forward` update on `refs/tags/*` is a high-signal event that must be emitted to an append-only audit sink before garbage collection can reclaim `old_oid`.

> [!NOTE]
> Under Git's `reftable` backend (introduced experimentally in Git 2.45 and maturing through 2025–2026), ref updates are written atomically into indexed binary tables with built-in update indices. While `reftable` eliminates race conditions and file-per-ref inode exhaustion, it still stores data locally on the Git node; external log shipping remains mandatory for tamper-resistant auditing.

## Failure Modes in VCS Observability

- **Direct filesystem bypasses**: Administrative scripts or SSH shell access running `git update-ref` directly on bare repositories bypass platform APIs and HTTPS/SSH proxies, leaving Plane 3 blind unless server-side hooks and filesystem audit rules (`auditd`) are enforced.
- **Unbound identity in hooks**: Logging `GIT_COMMITTER_EMAIL` instead of the platform-authenticated user ID (`GL_ID`, `GITEA_PUSHER_ID`, or SSH key fingerprint) allows trivial attribution spoofing.
- **Clock skew across HA nodes**: If Git storage nodes, database replicas, and reverse proxies drift by more than a few seconds, correlating an SSH login with a `receive-pack` hook and a control-plane PR merge fails during forensic reconstruction. Enforce NTP/chrony synchronization across all tiers.
