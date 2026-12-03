---
title: How the Reflog Works
---
# How the Reflog Works

Whenever a Git command updates `HEAD` or a branch reference, Git appends a record containing the previous object ID, the new object ID, your committer identity, a Unix timestamp, and a short description of the operation. Understanding the record format, lookup syntax, and index shifting lets you pinpoint any prior repository state in seconds.

![Git reflog recovery flow showing how dangling commits are rescued from .git/logs/HEAD](../../../images/diagram-vcs-reflog-recovery.svg)

## Anatomy of a reflog record

In a repository using the `files` ref backend, you can inspect the raw log directly in `.git/logs/HEAD` (in a `reftable` repository, use `git reflog show` instead of reading files under `.git/`). Each line has the same fixed structure:

```text
0000000000000000000000000000000000000000 a1b2c3d4e5f6... Alice <alice@example.com> 1743500100 +0000	commit (initial): init repo
a1b2c3d4e5f6... f7e8d9c0b1a2... Alice <alice@example.com> 1743500420 +0000	commit: add parser
f7e8d9c0b1a2... a1b2c3d4e5f6... Alice <alice@example.com> 1743500500 +0000	reset: moving to HEAD~1
```

Each line contains six tab-delimited/space-delimited fields:

1. **Old OID**: The 40-hex (or 64-hex for SHA-256) commit hash before the operation. All zeros (`0000...`) indicates ref creation.
2. **New OID**: The commit hash after the operation.
3. **Identity**: Name and email from `user.name` / `user.email` (or `GIT_COMMITTER_NAME` / `GIT_COMMITTER_EMAIL`).
4. **Timestamp and timezone**: Unix epoch seconds and UTC offset.
5. **Action and message** (after the tab character): The Git operation that triggered the update, such as `commit`, `commit (amend)`, `checkout: moving from A to B`, `reset: moving to ...`, `rebase (finish): ...`, or `pull: Fast-forward`.

## Inspecting reflogs with git reflog and git log

`git reflog` defaults to `git reflog show HEAD`. You can target any branch, remote-tracking ref, or `HEAD`, and combine it with standard `git log` formatting flags:

```bash
# Show HEAD reflog with relative or ISO timestamps
git reflog --date=iso -n 10

# Show the reflog for a specific branch
git reflog show main -n 10

# Filter reflog entries by the action/message text
git reflog --grep-reflog="rebase"

# View full commit diffs along the reflog timeline
git log -g --oneline -n 10
```

`git log -g` (short for `--walk-reflogs`) walks the reflog chronologically instead of walking parent pointers in the commit DAG. That distinction is crucial: `git log` follows commit parents and stops at the current branch tip, whereas `git log -g` follows the reflog journal across resets, rebases, and branch switches.

## Referencing entries with @{...} syntax

Git resolves `@{...}` expressions against the reflog of the named ref (or the current branch if no ref is named, and `HEAD` when on a detached `HEAD`):

| Expression | Meaning |
| :--- | :--- |
| `HEAD@{0}` | Current `HEAD` position (most recent entry) |
| `HEAD@{1}` | Where `HEAD` pointed immediately before the last move |
| `HEAD@{5}` | Five `HEAD` movements ago |
| `main@{2}` | Where `main` pointed two updates ago |
| `@{1}` | Previous position of the currently checked-out branch |
| `HEAD@{yesterday}` | Where `HEAD` pointed 24 hours ago |
| `main@{2026-03-01 09:00}` | Where `main` pointed at a specific wall-clock time |

> [!TIP]
> You can diff your current state against a reflog entry without checking anything out: `git diff HEAD@{1}` or `git diff main@{1.hour.ago}..main`.

## Managing and deleting individual entries

In addition to `show`, `git reflog` provides subcommands to test, prune, or remove entries:

```bash
# Check whether a ref has a reflog (exits 0 if present, 1 if not)
git reflog exists refs/heads/main

# Delete a single reflog entry by index (shifts older entries down by 1)
git reflog delete HEAD@{2}

# Expire entries older than a threshold (covered in detail in the 30-day window chapter)
git reflog expire --dry-run --all
```

## Common failure modes

1. **Shifting `@{n}` indices**: Every command that moves `HEAD` (including `git switch`, `git reset`, or `git commit`) prepends a new `HEAD@{0}` entry and increments every older index by one. Never rely on a memorized `HEAD@{3}` index after running another mutating command—copy the commit hash (`a1b2c3d`) from `git reflog` output and reference the hash directly.
2. **Time-based lookups on a fresh clone**: `git show main@{2.weeks.ago}` prints a warning and falls back to the oldest available entry if the repository was cloned yesterday, because reflog timestamps record when *your local clone* moved the ref, not the commit's author date.
3. **Confusing `HEAD` reflog with branch reflogs**: Running `git checkout other-branch` appends to `HEAD`'s reflog, not `main`'s. If you need to know which branch you were on before switching, check `git reflog show HEAD`, not `git reflog show main`.
4. **Disabled reflog on bare or custom-configured repos**: If `git config core.logAllRefUpdates` is `false`, Git silently skips writing reflog entries for new refs. Verify with `git config --get core.logAllRefUpdates`.
