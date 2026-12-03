---
title: git range-diff for Rewritten Series
---
# git range-diff for Rewritten Series

When a branch is rebased, amended, or squashed, a plain `git diff old_tip new_tip` mixes two unrelated sources of change: edits made by the author and upstream commits pulled in by the new base. `git range-diff` isolates only what changed in the patch series itself—pairing commits between the old and new versions, marking added or dropped commits, and showing a diff of diffs for modified patches and commit messages.

## Why Plain Diffs Fail on Rebased Branches

Consider a feature branch `feat` that originally branched from `main` at `M0` with three commits (`A1`, `B1`, `C1`). While `feat` is in review, `main` advances to `M2` with unrelated changes to shared files. The author fixes a bug in `B1` and runs `git rebase main`, producing `A2`, `B2`, `C2`.

- `git diff feat@{1} feat` compares the final snapshots, so every line changed between `M0` and `M2` appears alongside the author's fix in `B2`.
- `git range-diff` compares the patch series `M0..feat@{1}` against `M2..feat`. Because `A1` and `A2` introduce the same patch relative to their respective bases, `git range-diff` pairs them as identical and highlights only the delta between `B1` and `B2`.

## Invocation Forms

`git range-diff` accepts three primary forms depending on how the two commit ranges are specified.

### Two Explicit Ranges

Use two-dot ranges when the old and new series sit on different bases:

```bash
git range-diff main@{1}..feat-v1 main..feat-v2
```

### Base Plus Two Tips

When both series share the same base commit (for example, after `git commit --amend` or `git rebase -i` without moving the base), pass the base followed by the two branch tips:

```bash
git range-diff main feat-v1 feat-v2
```

Git expands this internally to `main..feat-v1` and `main..feat-v2`.

### Symmetric Three-Dot Shorthand

When comparing a local branch before and after a rewrite—or comparing a local branch against its remote tracking branch before force-pushing—use the three-dot form:

```bash
# Compare your current branch against its previous reflog position
git range-diff feat@{1}...feat

# Compare your rebased local branch against the un-pushed remote branch
git range-diff @{u}...HEAD
```

Git expands `A...B` into `B..A` and `A..B` (using the merge base of `A` and `B` as the common starting point for each side).

> [!TIP]
> Running `git range-diff @{u}...HEAD` right before `git push --force-with-lease` is a reliable sanity check: it confirms you did not accidentally drop a commit, corrupt a conflict resolution, or alter an unrelated patch during an interactive rebase.

## Reading the Output Format

Each line in the summary header pairs one commit from the first range with one commit from the second range:

```text
1:  8a1f3c2 = 1:  d4e9b10 feat(auth): add token parser
2:  3c7e1a9 ! 2:  9f2b8c4 fix(auth): handle expired claims
    @@ Metadata
      ## Commit message ##
         fix(auth): handle expired claims
     
    +    Closes #412
    +
      ## auth/claims.go ##
     @@ auth/claims.go: func validate(c Claims) error {
     -   if c.Exp < now {
     +   if c.Exp <= now {
     -       return ErrExpired
     +       return fmt.Errorf("%w: exp=%d", ErrExpired, c.Exp)
      }
3:  5b9d0e1 < -:  ------- debug: temporary logging
-:  ------- > 3:  7c4a2e8 test(auth): cover boundary timestamp
```

The status symbol between the two columns indicates how each commit changed:

| Symbol | Meaning |
| :--- | :--- |
| `=` | Patch and commit message are identical (different SHA only because of rebase/parent change). |
| `!` | Commit paired, but the patch, metadata, or commit message changed. |
| `<` | Commit existed in the old range and was dropped in the new range. |
| `>` | Commit is new in the second range (or diverged too far to pair with any old commit). |

Inside a `!` block, the diff is a **diff of diffs**:

- Outer-level markers (`+` and `-` in column 1, or highlighted in dual-color mode) show lines added to or removed from the patch itself.
- Inner-level markers (indented by one space) show the original context, additions, and deletions of the underlying patch.

Use `--dual-color` (enabled by default in modern Git configurations when color is active) to distinguish outer diff markers from inner patch markers at a glance.

## Matching Algorithm and Tuning

Under the hood, `git range-diff` builds a cost matrix comparing every commit in range 1 against every commit in range 2 using the Levenshtein-style distance of their diff text and commit messages. It then solves a linear assignment problem to find the minimum-cost pairing.

A commit pair is rejected (turning into `<` and `>`) when the cost of matching them exceeds a threshold controlled by `--creation-factor=<percent>` (default `60`).

| Flag | Effect | When to Use |
| :--- | :--- | :--- |
| `--creation-factor=90` | More aggressive pairing; tolerates larger edits. | A commit was heavily refactored or reworded during rebase, but you still want it paired rather than shown as `<` and `>`. |
| `--creation-factor=20` | Stricter pairing; splits dissimilar commits. | Two unrelated commits were falsely paired because both touched small boilerplate. |
| `--no-notes` | Excludes git notes from comparison. | Notes were added between v1 and v2 and clutter the metadata diff. |
| `--left-only` / `--right-only` | Suppresses `>` or `<` unmatched commits. | Focusing strictly on dropped commits (`--left-only`) or newly introduced ones (`--right-only`). |

## Production Workflows

### Reviewing a Force-Pushed Pull Request

Before fetching an updated PR branch that a contributor force-pushed, save the previous head or rely on the remote-tracking reflog:

```bash
# Save the v1 tip before fetching v2
git tag review/pr-412-v1 origin/pr-412
git fetch origin pr-412
git range-diff review/pr-412-v1...origin/pr-412
```

If you already ran `git fetch` without tagging first, check the reflog of the remote-tracking branch:

```bash
git range-diff origin/pr-412@{1}...origin/pr-412
```

### Embedding Range-Diffs in Patch Emails

For mailing-list and patch-driven workflows, `git format-patch` generates a range-diff automatically in the cover letter:

```bash
git format-patch --cover-letter --range-diff=v1 -v2 main..feat-v2
```

## Runnable Example

The following script creates a temporary repository, simulates a three-commit feature branch, advances `main`, amends and rebases the feature branch, and inspects the rewrite with `git range-diff`.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

printf 'line1\nline2\n' > app.txt
git add app.txt
git commit -q -m "chore: initial commit"

# Create feature branch v1
git switch -q -c feat main
printf 'alpha\n' > feat.txt
git add feat.txt
git commit -q -m "feat: add alpha"

printf 'beta\n' >> feat.txt
git add feat.txt
git commit -q -m "feat: add beta"

printf 'debug\n' > debug.txt
git add debug.txt
git commit -q -m "wip: debug file"

# Save v1 tip before rewriting
git branch feat-v1

# Advance main independently
git switch -q main
printf 'line3\n' >> app.txt
git add app.txt
git commit -q -m "chore: update app.txt on main"

# Rewrite feat: drop wip commit, modify beta, rebase onto main
git switch -q feat
git reset -q --hard HEAD~1
printf 'beta-fixed\n' > feat.txt
printf 'alpha\n' >> feat.txt
git commit -q --amend -m "feat: add beta (fixed)"
git rebase -q main

echo "=== Range-diff between v1 and rebased v2 ==="
git range-diff main@{1}..feat-v1 main..feat
```

## Failure Modes and Pitfalls

- **Reflog expiration on `@{u}` or `branch@{1}`:** Reflog entries expire (default 90 days for reachable, 30 days for unreachable) and do not exist in fresh shallow clones or CI runners. For CI or long-lived reviews, tag or store explicit v1 SHAs rather than relying on `@{1}`.
- **Noisy context when upstream heavily edited the same file:** Because `range-diff` compares unified diffs, a large context shift can inflate the cost score. Passing `-U0` reduces context sensitivity, though `git range-diff` passes diff options through to the inner diff generator.
- **Squashed commits:** If two commits (`A1`, `B1`) are squashed into `AB2`, `range-diff` pairs the larger commit with `AB2` (`!`) and marks the other as dropped (`<`). Raising `--creation-factor` helps pair the dominant commit, but cannot split a squashed commit back into two entries.

## Related Chapters

- [Interactive Rebase](../04-rebasing/02-interactive-rebase.md)
- [Amending Messages](03-amending-messages.md)
- [How Reflog Works](../../03-power-skills/02-reflog/01-how-reflog-works.md)
