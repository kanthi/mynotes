---
title: Git infrastructure for agent-scale development
---

# Git infrastructure for agent-scale development

When dozens or hundreds of autonomous coding agents operate concurrently against a codebase, Git stops behaving like a single-developer CLI and starts behaving like a high-concurrency distributed storage engine. A human developer runs `git status`, `git fetch`, and `git commit` a few times per hour; an agent swarm executing speculative fixes, running test suites, and opening pull requests generates orders of magnitude more clones, fetches, worktree creations, and ref updates. Standard defaults—full clones, unindexed packfiles, loose `files`-backend refs, and shared working trees—collapse under this load.

## Where Traditional Git Infrastructure Breaks at Agent Scale

Agent-scale workloads amplify four specific bottlenecks:

1. **Clone and Fetch Amplification**: Spawning 100 ephemeral agent sandboxes via `git clone` transfers the entire object history 100 times, saturating egress bandwidth and CPU on the Git server (`git upload-pack`).
2. **Working Tree Contention**: Multiple agents sharing one working directory corrupt `.git/index`, overwrite each other's uncommitted edits, and trigger race conditions on `HEAD` and `.git/index.lock`.
3. **Ref Advertisement and Locking**: Creating and deleting thousands of ephemeral `agent/<run-id>` branches causes `packed-refs` rewrite storms and `O(N)` ref advertisement payloads on every `git fetch`.
4. **Filesystem Metadata Overhead**: Checking out a 200,000-file monorepo into 50 container sandboxes multiplies inode usage and `lstat()` syscalls by 50x, stalling `git status` before an agent even reads a file.

```text
  Git Forge / Origin Server
         │
         │  (1) Single scheduled fetch / webhook sync
         ▼
  Local Bare Mirror Cache (/var/cache/git/monorepo.git)
    ├── --filter=blob:none (treeless/blobless) or full mirror
    ├── commit-graph + MIDX + reftable
         │
         ├──▶ Sandbox 1: git worktree add --detach (sparse-checkout)
         ├──▶ Sandbox 2: git worktree add --detach (sparse-checkout)
         └──▶ Sandbox N: git clone --reference-if-able --filter=blob:none
```

## Tiered Caching: Reference Mirrors and Partial Clones

Never point ephemeral agent sandboxes directly at the upstream origin for full clones. Instead, deploy a **local bare mirror** on the host or cluster node, updated on a short cadence or via webhook.

### Setting Up a Bare Reference Mirror

On a build host or agent orchestrator node, maintain one shared bare mirror:

```bash
# Initial mirror setup (run once on the host)
git clone --mirror https://git.example.com/org/monorepo.git /var/cache/git/monorepo.git

# Enable server-grade optimization inside the mirror
git -C /var/cache/git/monorepo.git config core.commitGraph true
git -C /var/cache/git/monorepo.git config gc.writeCommitGraph true
git -C /var/cache/git/monorepo.git maintenance run --task=commit-graph --task=pack-refs
```

Keep the mirror fresh without blocking agent startups:

```bash
# Atomic mirror update with pruning
git -C /var/cache/git/monorepo.git remote update --prune
```

### Spawning Agent Sandboxes from the Mirror

Depending on whether agents share a host filesystem or run in isolated VMs/containers, choose between **shared object alternates** and **blobless partial clones**.

### Option A: Shared Host (`--reference-if-able` + `--dissociate` vs Persistent Alternates)

If sandboxes are short-lived and share a read-only mount of `/var/cache/git/monorepo.git/objects`:

```bash
# Near-instant clone sharing the mirror's packfiles via .git/objects/info/alternates
git clone \
  --reference-if-able /var/cache/git/monorepo.git \
  --no-checkout \
  https://git.example.com/org/monorepo.git \
  /tmp/agent-sandbox-42
```

> [!CAUTION]
> A repository cloned with `--reference` (without `--dissociate`) depends on the mirror's packfiles via `.git/objects/info/alternates`. If the mirror runs `git gc` and prunes an object that a sandbox's branch still references, the sandbox repository becomes corrupt. On hosts using `--reference`, disable destructive pruning on the mirror or use `git repack -ad` only when no sandboxes are pinned to old commits.

### Option B: Network-Isolated Containers (`--filter=blob:none`)

When sandboxes cannot mount a shared host cache, use **blobless clones** (`--filter=blob:none`) combined with **sparse-checkout**. Git downloads all commits and trees (allowing full `git log`, `git blame`, and merge-base computation) but fetches file contents (blobs) lazily only for paths the agent checks out:

```bash
git clone \
  --filter=blob:none \
  --sparse \
  --branch main \
  https://git.example.com/org/monorepo.git \
  /workspace/agent-42

cd /workspace/agent-42
git sparse-checkout set --cone services/billing libs/auth
```

## Scaling Worktrees and Sparse Checkouts for Parallel Agents

For multi-agent orchestration on a single machine (for example, running 8–32 parallel coding agents against the same repository), `git worktree` eliminates duplicate `.git` object stores while giving each agent an isolated working tree, `HEAD`, and `index`.

### Provisioning an Isolated Agent Worktree

```bash
# Create an isolated worktree on a new branch off origin/main
git -C /var/cache/git/monorepo.git worktree add \
  -b "agent/task-8841" \
  /workspaces/agent-8841 \
  origin/main

# Enable per-worktree config so sparse-checkout and fsmonitor stay isolated
git -C /var/cache/git/monorepo.git config extensions.worktreeConfig true

# Restrict the agent's checkout to only the directories it needs
git -C /workspaces/agent-8841 sparse-checkout init --cone --sparse-index
git -C /workspaces/agent-8841 sparse-checkout set services/payments
```

Enabling `extensions.worktreeConfig = true` is critical: without it, `git sparse-checkout` settings leak across all worktrees in `.git/config`, causing one agent's sparse filter to wipe files out of another agent's workspace.

### Teardown and Leak Prevention

Agents crash, time out, or get killed mid-task. Always pair worktree creation with deterministic cleanup:

```bash
# Force-remove worktree even if the agent left dirty files
git -C /var/cache/git/monorepo.git worktree remove --force /workspaces/agent-8841

# Clean up any leftover administrative metadata if the directory was deleted externally
git -C /var/cache/git/monorepo.git worktree prune --expire=now

# Delete the ephemeral local branch if it was not promoted
git -C /var/cache/git/monorepo.git branch -D "agent/task-8841" 2>/dev/null || true
```

## Protocol v2, `fsmonitor`, and Server-Side Protections

### Enforce Git Wire Protocol v2

Protocol v2 (`protocol.version = 2`) moves ref filtering from the server's initial advertisement to the client's `ls-refs` request. In a repository with 50,000 refs, an agent fetching `main` receives 1 ref instead of 50,000:

```bash
git config --system protocol.version 2
```

### Enable `core.fsmonitor` in Long-Lived Agent Environments

In repositories with >50,000 tracked files, an agent running `git status` or `git diff` after every file edit wastes seconds scanning unchanged directories. Git's built-in `fsmonitor--daemon` watches filesystem events and answers "which files changed since the last index check" in milliseconds:

```bash
git config core.fsmonitor true
git config core.untrackedCache true
```

> [!WARNING]
> Inside ephemeral Docker containers with overlayfs or bind-mounted host volumes, `inotify` watch limits (`fs.inotify.max_user_watches`) can be exhausted quickly if 20+ containers each spawn `fsmonitor--daemon`. Enable `core.fsmonitor` only when host watch limits are sized accordingly or when using a single shared host with worktrees.

### Rate-Limiting and Ref-Namespace Hygiene

Agent pipelines that push directly to `refs/heads/agent/*` pollute branch listings for human developers and trigger CI webhooks on every intermediate checkpoint. Isolate machine-generated refs into a dedicated namespace:

- Push speculative agent checkpoints to `refs/agents/<agent-id>/<run-id>` instead of `refs/heads/`.
- Configure CI and forge webhooks to ignore `refs/agents/*` unless explicitly promoted to a pull request branch.
- Expire and delete `refs/agents/*` refs older than 7 days via a scheduled server job so `packed-refs` or `reftable` stays compact.

For deeper coverage of packfile geometry, ref-backend lock contention, and worktree internals under concurrent load, see [Git under agentic load: packing, refs, and worktree isolation](05-git-under-agentic-load.md).
