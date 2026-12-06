---
title: Emerging Trends
---

# Emerging Trends

Version control engineering in 2025–2026 is driven by three pressures: monorepos reaching tens of millions of files, distributed teams operating with thousands of concurrent branches and tags, and AI coding agents generating high-frequency parallel edits. Classic Git defaults—full history clones, flat loose-file references, and single-worktree human workflows—hit severe I/O and locking ceilings under these workloads.

## Next-Generation VCS Clients and Backends

### Jujutsu (`jj`) and Conflict-as-Data

Jujutsu (`jj`) replaces Git's three-tree model (working directory, staging index, `HEAD`) with a single model where the working copy is automatically snapshotted as a commit. Two architectural shifts make `jj` suited for complex rebasing and multi-agent workflows:

- **First-class conflicts**: Rebasing a stack of 15 commits never aborts halfway through when a conflict occurs. `jj` records the conflict algebraically inside the commit tree itself, finishes rebasing the entire stack, and lets you resolve conflicts in any order.
- **The operation log (`jj op log`)**: Every repository mutation—rebases, squashes, bookmark moves, working-copy snapshots—is recorded in an append-only operation log, making `jj undo` or `jj op restore <op-id>` deterministic even after complex multi-branch rewrites.

### Sapling and Virtualized Working Copies

Meta's **Sapling** client (derived from Mercurial's scalable architecture with Git backend support) targets repositories too large to materialize on disk. Paired with **EdenFS**, a virtual filesystem, Sapling mounts a multi-terabyte monorepo without downloading or writing files until a build tool or editor reads them. Checkout times drop from minutes to sub-second regardless of repository size.

### Git's `reftable` Backend

Historically, Git stored references as individual files under `.git/refs/heads/...` combined with a single monolithic `packed-refs` file. In repositories with 50,000+ refs (common in CI-heavy monorepos), deleting or updating a branch requires rewriting the entire `packed-refs` file, causing lock contention and filesystem metadata thrashing.

Git 2.45+ introduced production support for the **reftable** backend, a binary block-based format with prefix compression, binary search, and atomic transactions:

```bash
# Initialize a new repository using the reftable reference backend
git init --ref-format=reftable my-high-ref-repo
cd my-high-ref-repo

# Verify the configured reference format
git rev-parse --show-ref-format
# Output: reftable

# Migrate an existing repository's ref storage to reftable (Git 2.45+)
git refs migrate --ref-format=reftable
```

> [!IMPORTANT]
> Before migrating an existing repository to `reftable` on developer machines or CI runners, verify that every tool reading `.git/` (IDE plugins, `libgit2`, `go-git`, custom hooks) supports `extensions.refStorage = reftable`. Older clients will fail to open the repository.

## Scaling Massive Monorepos in Stock Git

Even without switching clients, modern Git provides a production stack for large repositories through **Scalar**, partial clones, and cone-mode sparse checkouts.

```bash
# Clone a massive repository using Scalar (enables partial clone,
# sparse-checkout cone mode, commit-graph, fsmonitor, and background maintenance)
scalar clone https://git.example.com/org/monorepo.git

# Narrow the working tree to only the directories your team builds
cd monorepo/src
git sparse-checkout set --cone services/payments libs/auth-sdk
```

Under the hood, `scalar clone` configures:

1. **Blobless partial clone (`--filter=blob:none`)**: Downloads all commits and trees so `git log` and `git blame` work locally, while fetching file blobs lazily over HTTPS/SSH only for paths in the sparse checkout.
2. **Cone-mode sparse checkout**: Evaluates directory prefixes in $O(1)$ hash lookups instead of regex-matching `.gitignore`-style patterns across millions of paths.
3. **FSMonitor daemon (`core.fsmonitor=true`)**: Uses OS filesystem event notifications (`inotify` on Linux, `FSEvents` on macOS, `ReadDirectoryChangesW` on Windows) so `git status` completes in milliseconds instead of scanning every directory.
4. **Background maintenance (`git maintenance start`)**: Periodically writes `commit-graph` files, incremental multi-pack-indexes (`MIDX`), and bitmaps without blocking interactive commands.

## AI-Assisted Workflows and Agentic Isolation

AI coding agents change repository access patterns in two ways:

- **Concurrent isolated workspaces**: Running multiple autonomous agents on the same repository requires filesystem isolation so parallel builds and file edits do not collide on `.git/index.lock` or `target/` build artifacts. Using `git worktree add` (or `jj workspace add`) gives each agent an independent working directory sharing a single `.git` object store.
- **Provenance and commit hygiene**: High-frequency agent edits can flood history with noisy micro-commits. Production teams enforce squash-on-merge policies, `Co-authored-by:` trailers for AI attribution, and cryptographic commit signing (`gpg.format = ssh` or Sigstore `gitsign`) in CI to distinguish automated patches from human-reviewed merges.

```bash
# Spawn an isolated worktree for an automated refactoring task
git worktree add -b agent/migrate-http-client ../wt-http-client origin/main

# Inspect active worktrees and clean up after merge
git worktree list
git worktree remove ../wt-http-client
```

## Failure Modes

- **Partial clone latency cliffs**: Running `git grep` across an un-scoped repository or `git log -S <string>` (pickaxe search) on a `--filter=blob:none` clone forces Git to fetch thousands of historical blobs over the network, stalling the command or exhausting rate limits. Scope searches with pathspecs (`git grep pattern -- services/payments/`) or maintain a full-blob CI/archaeology mirror for global searches.
- **`reftable` incompatibility with third-party Git libraries**: While upstream Git supports `reftable`, many language-native libraries (`go-git`, older `JGit` or `libgit2` builds) still assume `.git/HEAD` and `.git/refs/` are plain text files. Pin `reftable` to server-side or CLI-only environments until your entire toolchain explicitly supports it.
- **Worktree lock and hook collisions**: Multiple `git worktree` checkouts share a single `.git/config` and `.git/hooks/` directory. A pre-commit hook that writes to a hardcoded relative temp path or assumes `pwd` is the only active build breaks when two agents run hooks concurrently. Make all hooks stateless and scoped to `$PWD` or `mktemp -d`.
- **Stale background maintenance locks**: If `git maintenance` or an IDE background `git fetch` crashes while holding `.git/gc.pid` or `.git/index.lock`, subsequent automated pushes fail. Ensure CI runners disable background maintenance (`git config maintenance.auto false`) and use ephemeral clean workspaces.
