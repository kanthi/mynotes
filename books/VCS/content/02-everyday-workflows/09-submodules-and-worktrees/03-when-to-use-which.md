---
title: When to Use Which
---
# When to Use Which

Submodules and worktrees are not competing implementations of the same feature; they solve orthogonal problems. Choosing the wrong one—or forcing one to do the other's job—creates unnecessary operational friction.

- Use **submodules** when one repository must **compose another repository at a pinned commit**.
- Use **worktrees** when you need **parallel working directories of the same repository** on different branches or commits.

## Decision Matrix

| Dimension | Git Submodules | Git Worktrees |
| :--- | :--- | :--- |
| **Core problem** | Cross-repository dependency pinning | Parallel checkouts of one repository |
| **Repository boundary** | Multiple distinct Git repositories | Single Git repository and object store |
| **Commit relationship** | Parent pins child to an exact commit hash | Sibling directories move independently |
| **Access control** | Can point to repos with different permissions | All worktrees share the same repo permissions |
| **Disk efficiency** | Separate object store per submodule | Single shared `.git/objects` across all worktrees |
| **CI/CD complexity** | Requires `--recurse-submodules` and token scope for private dependencies | Local developer workflow; CI normally clones a single branch |
| **Concurrency** | One branch/commit per superproject checkout | Multiple active branches, builds, or test runs simultaneously |

## When Submodules Are the Right Tool

Submodules shine when strict version pinning across repository boundaries is non-negotiable and a language-native package manager is unavailable or insufficient:

1. **C/C++, embedded, and firmware dependencies**: Projects without a universal package registry often vendor third-party SDKs, HALs, or cryptography libraries as submodules so builds remain deterministic offline and in CI.
2. **Hardware, FPGA, and ASIC IP blocks**: Verification and synthesis pipelines require cryptographic certainty that commit `X` of the SoC repo builds against exact commit `Y` of an IP core repo.
3. **Separate access-control or licensing boundaries**: Public open-source core repositories can reference optional private enterprise modules (or vice versa) without merging histories into one repository.
4. **Upstream source patching**: When you need to carry local patches on top of an upstream dependency while preserving full upstream Git history for rebasing.

### When to Avoid Submodules

Do **not** use submodules if:
- You control all components and they release together in lockstep—a **monorepo** (optionally combined with `git sparse-checkout` and partial clones `--filter=blob:none`) eliminates gitlink synchronization overhead.
- Your ecosystem already has a strong lockfile-based package manager (Go modules, Cargo, npm/pnpm, uv/pip, Maven) that handles transitive dependency resolution and caching cleanly.
- You want every developer commit in a shared library to automatically take effect without an explicit superproject bump commit.

## When Worktrees Are the Right Tool

Worktrees are built for **concurrent local workflows** inside a single repository:

1. **Zero-disruption hotfixes and code review**: Keep your feature branch untouched (with editor state, half-written tests, and compiled build artifacts intact) while checking out `main` or a PR branch in a second worktree to reproduce a bug or run tests.
2. **Parallel builds and long test suites**: Run an integration test suite or release build in `../repo-test` while continuing to edit code in `./repo` without invalidating compiler caches (`target/`, `build/`).
3. **Concurrent AI coding agents and automated tooling**: Assign each agent or background task its own worktree and branch (`feat/agent-1`, `feat/agent-2`) so agents never overwrite each other's working tree or staging index while still sharing one `.git/objects` store.
4. **Side-by-side benchmarking and `git bisect`**: Check out the baseline tag with `--detach` in a second worktree to run A/B benchmarks against your feature branch.

### When to Avoid Worktrees

Do **not** use worktrees if:
- You need two directories checked out to the **exact same branch** simultaneously for editing (Git forbids this; use separate clones or `--detach` for read-only inspection).
- Your build system relies on fixed absolute paths or global singleton services (e.g., a hardcoded database port or Docker volume name) that cannot be parameterized per directory.
- You are on a constrained environment where duplicating `node_modules/` or compiled `target/` directories across checkouts exceeds available disk space—in that case, consider `git switch` with `git stash` or a shared build cache like `sccache` / `pnpm` store.

## Combining Both in One Workflow

Submodules and worktrees compose naturally when a project with external dependencies also needs parallel branch development:
- The superproject uses **submodules** to pin `vendor/libfoo` at an exact commit hash.
- Developers use **worktrees** on the superproject to work on `feat/v2` and `hotfix/crash` simultaneously, with each worktree checking out the `vendor/libfoo` commit pinned by its respective branch.

> [!NOTE]
> Whenever you evaluate `git subtree` as a middle ground between submodules and monorepos, remember that `git subtree` copies the dependency's files directly into the parent repository's history. It removes the need for `--recurse-submodules` on clone, at the cost of mixing external history into your repository and making upstream syncs more verbose.
