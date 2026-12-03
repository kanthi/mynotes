---
title: Theory
---
# Theory: Bisect is Binary Search on First-Parent History

Finding which commit introduced a regression across 10,000 commits by linear inspection is `O(N)`. `git bisect` reduces the search to `O(log2 N)` steps—around 13 to 14 checks for 10,000 commits, and ~20 checks for a million commits—by treating commit history as a partially ordered Directed Acyclic Graph (DAG) and repeatedly partitioning the suspect commit set in half.

## How Git chooses the midpoint in a DAG

In a purely linear history (`C1 <- C2 <- ... <- C8`), binary search picks the middle commit `C4` directly. Real repositories are DAGs with parallel feature branches and merge commits, so there is no single linear array index.

When you mark a `bad` commit and one or more `good` commits, Git constructs the **suspect set**: all commits reachable from `bad` that are *not* reachable from any `good` commit (`good..bad`). At each step, `git bisect` computes a weight for every commit in the suspect set—specifically, the minimum of:

- the number of suspect ancestors reachable from that commit (including itself), and
- the number of remaining suspect commits if that commit turns out to be `good`.

Git selects the commit that maximizes this minimum weight, guaranteeing that every test eliminates roughly half of the remaining suspect commits in the worst case.

```text
Good: G (known clean)
Bad:  B (known broken)

        A1 --- A2 (feature A)
       /         \
G --- M1 -------- M2 --- M3 --- B
       \                /
        B1 --- B2 -----/ (feature B)

Full DAG search: tests A1, A2, B1, B2 individually (~log2 of all commits)
--first-parent:  tests only M1, M2, M3 (jumps whole merged PRs in one step)
```

## Why --first-parent matters on merge-heavy repos

In repositories using pull-request merges (especially with squash-or-merge workflows where individual topic-branch commits may not compile or pass CI independently), testing an intermediate commit inside a feature branch often fails for unrelated reasons. Passing `--first-parent` (supported since Git 2.29) restricts `git bisect` to the mainline spine:

```bash
git bisect start --first-parent
git bisect bad HEAD
git bisect good v2.4.0
```

With `--first-parent`, `git bisect` follows only the first parent of each merge commit, isolating the exact **merge commit** that introduced the bug into `main`. Once you identify the guilty merge `M2`, you can inspect the PR diff (`git show M2`) or run a second, narrower bisect inside `M2^1..M2^2` if needed.

## The monotonicity requirement

Binary search relies on a strict invariant: within the suspect range `good..bad`, the property being tested must transition from `good` to `bad` **exactly once** along every path from `good` to `bad`. When that assumption breaks, bisect can return a misleading commit:

1. **Flaky tests**: A non-deterministic test that fails on a genuinely good commit causes bisect to discard the second half of history and converge on an innocent earlier commit.
2. **Temporarily broken then fixed then broken again**: If a bug was introduced at `C10`, fixed at `C20`, and reintroduced at `C50`, bisect may land on `C10` or `C50` depending on where the midpoint falls.
3. **Unrelated build failures**: Commits that fail to compile cannot be classified as `good` or `bad` for the runtime bug you are chasing.

For untestable commits (such as a broken build), never guess `good` or `bad`—mark them with `git bisect skip`:

```bash
git bisect skip
# Or skip an entire broken range at once
git bisect skip v2.4.1..v2.4.3
```

When a commit is skipped, Git selects a nearby untested commit with a slightly different ancestor split (using a pseudo-random tie-breaker among high-weight commits) so the search does not stall. If the true regression sits inside a contiguous block of skipped commits, `git bisect` finishes by printing the entire set of candidate commits that could have introduced the change.

## Custom terms for finding fixes instead of regressions

By default, `git bisect` assumes old = `good` and new = `bad`. When you are trying to find which commit *fixed* a bug or *introduced* a performance improvement, custom terms invert the mental polarity without reversing your test logic:

```bash
git bisect start --term-old=broken --term-new=fixed
git bisect fixed HEAD
git bisect broken v2.1.0
```

`git bisect` still performs the exact same DAG binary search, tracking the transition from `--term-old` to `--term-new` and reporting the first `--term-new` commit.

> [!NOTE]
> `git bisect` stores its state inside `.git/BISECT_*` files (and checks out a detached `HEAD` during the search). Always finish with `git bisect reset` to return `HEAD` to your original branch and clean up temporary bisect refs.
