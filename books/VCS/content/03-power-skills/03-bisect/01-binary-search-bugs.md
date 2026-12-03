---
title: Binary Searching Bugs with Git Bisect
---

# Binary Searching Bugs with Git Bisect

When a regression surfaces in a codebase with thousands of commits between the last known working release and `HEAD`, linear inspection fails. Checking every commit is $O(N)$, whereas `git bisect` performs a binary search over the commit Directed Acyclic Graph (DAG), isolating the exact introducing commit in $\lceil \log_2 N \rceil$ steps. Across 1,024 commits, `git bisect` requires at most 10 evaluations; across 1,000,000 commits, at most 20.

![Git bisect binary search workflow showing good, midpoint, bad commits and exit code contract](../../../images/diagram-vcs-bisect-search.svg)

## How Git Bisect Traverses the Commit DAG

Git does not bisect over a flat array of timestamps; it bisects over reachability in the commit graph. Given a set of `bad` commits (defaulting to a single tip) and one or more `good` commits, Git computes the reachable subgraph `bad ^good` (commits reachable from `bad` and not reachable from any `good` commit).

At each iteration, Git selects a midpoint commit $c$ that minimizes the maximum remaining search space regardless of whether $c$ turns out to be good or bad. Specifically, it chooses a commit whose ancestor count within the remaining subgraph is closest to half the total remaining commits.

```bash
# Start a bisect session with explicit bounds
git bisect start HEAD v2.14.0

# Inspect what Git is about to test
git show --oneline -s HEAD
```

Git checks out the midpoint in a detached `HEAD` state and records the session state under `.git/BISECT_*` files:

```text
.git/
├── BISECT_START       # Original branch or commit to return to on reset
├── BISECT_TERMS       # Active terms (default: "bad" and "good")
├── BISECT_LOG         # Replayable log of all bisect decisions
├── BISECT_NAMES       # Optional pathspecs restricting the search
├── BISECT_ANCESTORS_OK
└── refs/bisect/       # Temporary refs: bad, good-<sha>, skip-<sha>
```

> [!NOTE]
> Because bisect state lives in `.git/refs/bisect/` and `.git/BISECT_*`, you can pause a session, inspect files, and resume later. Always run `git bisect reset` when finished to delete the temporary refs and return to your original branch.

## Core Interactive Workflow

An interactive bisect session follows a tight loop:

```bash
# 1. Start and supply initial known-bad and known-good commits
git bisect start
git bisect bad HEAD
git bisect good v2.14.0

# 2. Build/test the checked-out midpoint, then classify it
git bisect good    # Bug is absent here; search newer half
git bisect bad     # Bug is present here; search older half
git bisect skip    # Commit cannot be built or tested (e.g. broken build)
```

You can combine `start` with the initial bounds in one command (`git bisect start <bad> <good>...`). Once the remaining candidate set narrows to a single commit, Git prints the exact culprit:

```text
a4f9c21d8b3e7f1234567890abcdef1234567890 is the first bad commit
commit a4f9c21d8b3e7f1234567890abcdef1234567890
Author: Alice <alice@example.com>
Date:   Tue Mar 18 14:22:10 2026 +0000

    refactor(auth): cache JWKS keys without TTL jitter
```

## Custom Terms: Searching for Fixes or Behavior Changes

By default, `git bisect` assumes the older state is `good` and the newer state is `bad`. When searching for the commit that *fixed* a bug, *improved* latency, or changed a feature flag, `good`/`bad` terminology is inverted and error-prone. Use `git bisect terms` or `--term-old` / `--term-new`:

```bash
# Find which commit fixed a memory leak between v2.10.0 (broken) and main (fixed)
git bisect start --term-old=broken --term-new=fixed
git bisect fixed main
git bisect broken v2.10.0

# Mark midpoints using the custom terms
git bisect broken   # Still leaks
git bisect fixed    # Leak is gone
```

`git bisect terms` prints the active terms at any point during the session.

## Handling Merges, First-Parent History, and Pathspecs

Real repositories are rarely linear chains. Pull-request workflows create merge commits whose side branches may contain unbuilt work-in-progress commits or unrelated changes.

### Restricting to Merge Commits with `--first-parent`

When a team enforces squash-or-merge with green CI on `main`, testing individual commits inside a feature branch often hits uncompilable intermediate states. Passing `--first-parent` restricts `git bisect` to the mainline spine (`HEAD^1`), jumping between merge commits:

```bash
git bisect start --first-parent HEAD v2.14.0
```

Once `--first-parent` identifies the offending merge commit $M$, you can start a second, narrower bisect over the feature branch range `M^2 ^M^1` if you need the exact sub-commit.

### Narrowing the Search with Pathspecs

If a regression is isolated to a subsystem (for example, `pkg/scheduler/`), appending `-- <pathspec>` after the initial revisions tells Git to consider only commits that touched those paths:

```bash
git bisect start HEAD v2.14.0 -- pkg/scheduler/ cmd/worker/
```

Git still checks out full repository snapshots at each midpoint, but it skips commits whose trees are identical under the specified paths, shrinking $N$ dramatically in monorepos.

## Non-Monotonic History and `git bisect skip`

Binary search assumes monotonicity: every ancestor of a `good` commit is `good`, and every descendant of a `bad` commit is `bad`. Two common situations violate or complicate this assumption:

1. **Unbuildable commits (`skip`)**: A commit fails to compile or lacks a required migration. Running `git bisect skip` tells Git to pick a nearby alternative commit instead of the midpoint. If a whole range of commits is unbuildable, pass a range: `git bisect skip v2.14.1..v2.14.4`.
2. **Multiple regressions or reverts**: If a bug was introduced, reverted, and later reintroduced, binary search can converge on a misleading boundary. Verify the identified commit's parent (`git bisect reset` or `git show <sha>^`) to confirm the transition actually happened at that commit.

```bash
# Visualize remaining candidates during a tricky bisect
git bisect visualize --oneline
# Or without a GUI, inspect the bisect log
git bisect log
```

If you accidentally mark a commit incorrectly (for instance, typing `good` instead of `bad`), save the log, edit the wrong line, and replay it:

```bash
git bisect log > /tmp/bisect.log
# Edit /tmp/bisect.log to fix the mistaken entry
git bisect reset
git bisect replay /tmp/bisect.log
```

## Failure Modes and Safeguards

| Failure Mode | Symptom | Mitigation |
| :--- | :--- | :--- |
| Dirty working tree | `git bisect` refuses to check out midpoint or carries local edits into tests | Commit, stash, or run bisect in a dedicated `git worktree` |
| Untracked build artifacts | Stale binaries or `node_modules` mask the checked-out commit's behavior | Run `git clean -fdx` (or out-of-tree builds) in the test step |
| Wrong `good`/`bad` polarity | Bisect converges on the wrong end of the range | Use `--term-old` / `--term-new` when hunting fixes |
| Skipping too many commits | Git reports multiple possible first bad commits | Narrow with `--first-parent` or fix build environment in wrapper |
| Leaving session active | Subsequent `git` commands operate on detached `HEAD` | Always finish with `git bisect reset` |

> [!TIP]
> Running `git bisect` inside a dedicated worktree (`git worktree add ../bisect-wt HEAD`) keeps your primary working directory, IDE state, and uncommitted edits untouched while the search runs.

Related chapters: [Automate Bisect with Tests](02-automate-with-tests.md), [2 AM Production Debugging](03-production-debugging.md), and [Hands-On: git bisect](04-hands-on-bisect.md).
