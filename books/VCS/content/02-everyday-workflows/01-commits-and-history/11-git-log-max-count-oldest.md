---
title: Git --max-count-oldest without the --reverse Trap
---

# Git `--max-count-oldest` without the `--reverse` Trap

When you want to inspect the **first** (oldest) commits in a repository or branch range, combining `-n` (`--max-count`) with `--reverse` produces the wrong commits. Git evaluates `--max-count` *during* the newest-first graph walk and applies `--reverse` only *after* the count limit has already discarded older history. Git's `--max-count-oldest` option solves this directly by keeping the tail of the traversal rather than the head.

## The `--reverse -n` Trap

Create a 5-commit repository in `/tmp/vcs-oldest-trap` to observe the exact order of evaluation:

```bash
mkdir -p /tmp/vcs-oldest-trap
cd /tmp/vcs-oldest-trap
git init -qb main

for i in 1 2 3 4 5; do
  printf "%s\n" "$i" >> seq.txt
  git add seq.txt
  git commit -qm "commit $i"
done
```

A developer trying to read the first 2 commits in chronological order often writes:

```bash
git log --oneline --reverse -n 2
```

```text
e4f5a6b commit 4
f7a8b9c commit 5
```

Instead of `commit 1` and `commit 2`, Git printed `commit 4` and `commit 5`. The pipeline inside `git log` ran in this order:

1. Walk backwards from `HEAD` (`commit 5` -> `commit 4` -> ...).
2. Stop as soon as `-n 2` commits are collected (`commit 5`, `commit 4`).
3. Reverse that 2-element buffer (`commit 4`, `commit 5`).

> [!WARNING]
> `--reverse -n N` returns the **N newest** commits in chronological order, never the N oldest commits.

## Using `--max-count-oldest=<N>`

`--max-count-oldest=<N>` limits the output to the **last** `<N>` commits that would be shown by the traversal (the oldest `<N>` commits in the selected range):

```bash
git log --oneline --max-count-oldest=2
```

```text
b2c3d4e commit 2
a1b2c3d commit 1
```

To display those oldest 2 commits in chronological order (oldest first), combine `--max-count-oldest=2` with `--reverse`:

```bash
git log --oneline --reverse --max-count-oldest=2
```

```text
a1b2c3d commit 1
b2c3d4e commit 2
```

Because `--max-count-oldest=2` retains the oldest 2 commits from the traversal, `--reverse` now prints `commit 1` followed by `commit 2`.

## Combining with Ranges, Filters, and `--skip`

`--max-count-oldest` applies *after* revision ranges and filters (`--author`, `--grep`, `--since`, pathspecs), so it always gives the oldest matching commits within your query:

```bash
# Oldest 3 commits that touched src/auth/ on a feature branch since main
git log --oneline --reverse --max-count-oldest=3 main..HEAD -- src/auth/

# Oldest 5 commits by a specific author in the last year
git log --oneline --reverse --max-count-oldest=5 --author="Kanthi" --since="1 year ago"
```

When `--max-count-oldest` is paired with `--skip=<M>`, `--skip` drops `<M>` commits from the newest end before `--max-count-oldest` selects from the remaining oldest commits. Avoid mixing `--skip` and `--max-count-oldest` unless you intentionally want to exclude recent tips.

## Portable Fallback for Older Git Versions

`--max-count-oldest` is available in modern Git releases (such as Git 2.56+). If a CI container or legacy server runs an older Git binary that rejects `--max-count-oldest`, use `git rev-list --reverse` piped to `head` (or `tail` without `--reverse`):

```bash
# Portable across all Git versions: oldest 2 commits in chronological order
git rev-list --reverse HEAD | head -n 2 | xargs -r git show -s --oneline
```

> [!NOTE]
> `git rev-list --reverse HEAD | head -n 2` still walks the full reachable graph before `head` closes the pipe with `SIGPIPE`, so on multi-hundred-thousand-commit monorepos, scoping the range (`main..HEAD` or `--since`) keeps queries fast.

## Failure Modes

### Confusing `--max-count-oldest` on Merged History

In a repository with parallel feature branches, "oldest" is determined by Git's commit traversal order (committer date order by default, or `--topo-order` / `--date-order`). If two branches were committed at different times and merged later, pass `--date-order` or `--topo-order` alongside `--max-count-oldest` when deterministic ordering across merges matters.

### Using `-n` and `--max-count-oldest` Together

Passing both `-n` and `--max-count-oldest` applies both caps—`-n` stops the walk early at the newest commits, leaving `--max-count-oldest` to slice from those newest commits rather than the true root of history. Never combine `-n` with `--max-count-oldest`.

### Cleanup

```bash
cd ~
rm -rf /tmp/vcs-oldest-trap
```
