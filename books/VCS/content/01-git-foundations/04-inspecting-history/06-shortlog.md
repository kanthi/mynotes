---
title: git shortlog
---

# git shortlog

`git shortlog` aggregates `git log` output by author (or committer, or trailer) to produce release notes, contributor summaries, and ownership audits. Instead of listing commits chronologically, it groups commit subjects under each contributor's name.

## Essential flags and workflows

By default, `git shortlog` prints each author's name, their commit count, and the indented subject line of every commit they authored:

```bash
# Summarize commits between two release tags
git shortlog v2.4.0..v2.5.0
```

```text
Alice Chen (3):
      Fix race condition in connection pool
      Add retry backoff for transient 503s
      Document pool_size configuration

Bob Patel (1):
      Upgrade Go toolchain to 1.24
```

Combine flags to turn raw commit lists into clean release summaries or metrics:

| Flag | Effect | Common use |
| :--- | :--- | :--- |
| `-s` (`--summary`) | Suppress commit subjects; print only counts and names | Contributor leaderboards and bus-factor checks |
| `-n` (`--numbered`) | Sort contributors by commit count descending | Ranking top contributors |
| `-e` (`--email`) | Include email addresses next to names | Auditing bot accounts and duplicate identities |
| `-c` (`--committer`) | Group by committer instead of author | Finding who merged or cherry-picked commits |
| `--no-merges` | Exclude merge commits from counts and lists | Cleaning up release notes |
| `--group=<type>` | Group by `author`, `committer`, or `trailer:<key>` | Crediting `Co-authored-by` or `Signed-off-by` |
| `-w[<width>,<in1>,<in2>]` | Wrap long subjects and control indentation | Formatting release notes for Markdown/email |

### Crediting co-authors with `--group=trailer:`

Modern pull-request workflows frequently use `Co-authored-by:` trailers for pair programming and squash merges. Use `--group` (available in Git 2.38+) to include trailers in contributor summaries:

```bash
# Count both primary authors and co-authors in v2.4.0..v2.5.0
git shortlog -sn --no-merges \
  --group=author \
  --group=trailer:co-authored-by \
  v2.4.0..v2.5.0
```

> [!WARNING]
> **TTY vs pipe trap:** If you run `git shortlog -sn` with *no* revision argument (like `HEAD` or `v1..v2`) in a non-interactive script or pipeline where standard input is not a terminal, `git shortlog` waits to read `git log` output from `stdin` and appears to hang. Always pass an explicit revision or range (`git shortlog -sn HEAD`) in scripts and CI jobs.

## Normalizing identities with `.mailmap`

Developers change emails, switch between work and personal machines, or commit with inconsistent capitalization (`alice` vs `Alice Chen`). Without normalization, `git shortlog` splits one person across multiple entries.

A `.mailmap` file at the root of the repository maps historical names and emails to a single canonical identity **without rewriting commit history**. `git shortlog` honors `.mailmap` automatically by default.

`.mailmap` supports four mapping forms:

```text
# 1. Canonical name for an existing email
Alice Chen <alice@example.com>

# 2. Canonical email mapped from an old email (keeps commit's author name)
<alice@example.com> <alice@old-laptop.local>

# 3. Canonical name and email mapped from an old email
Alice Chen <alice@example.com> <alice@old-laptop.local>

# 4. Canonical name and email mapped from an exact old name + old email pair
Alice Chen <alice@example.com> Alice C. <dev@personal.org>
```

Test `.mailmap` rules before committing them using `git check-mailmap`:

```bash
git check-mailmap "Alice C. <dev@personal.org>"
# Output: Alice Chen <alice@example.com>
```

To enable `.mailmap` resolution in `git log` and `git blame` as well, set `log.mailmap`:

```bash
git config log.mailmap true
```

## Runnable example: release summary with `.mailmap`

Run this script to see `.mailmap` consolidate duplicate author entries and `--group=trailer:co-authored-by` credit a pair-programmer:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

echo "v1" > README.md
git add README.md
GIT_AUTHOR_NAME="alice" GIT_AUTHOR_EMAIL="alice@local" \
  git commit -q -m "Initial release"
git tag v1.0.0

echo "v2" > README.md
git add README.md
GIT_AUTHOR_NAME="Alice Chen" GIT_AUTHOR_EMAIL="alice@example.com" \
  git commit -q -m "Add metrics endpoint" -m "Co-authored-by: Bob Patel <bob@example.com>"

echo "=== Before .mailmap ==="
git shortlog -sne HEAD

cat <<'EOF' > .mailmap
Alice Chen <alice@example.com> <alice@local>
EOF

echo "=== After .mailmap ==="
git shortlog -sne HEAD

echo "=== Release v1.0.0..HEAD including co-authors ==="
git shortlog -sn --group=author --group=trailer:co-authored-by v1.0.0..HEAD

rm -rf "$repo"
```

## Failure modes and edge cases

1. **Commit count is a poor productivity metric.** Automated bots (`dependabot[bot]`, `renovate[bot]`), squash-merge habits, and commit granularity skew raw counts. Use `git shortlog` for release notes and ownership discovery, never for individual performance evaluation.
2. **Hanging pipelines without `HEAD`.** As noted above, `git log ... | git shortlog -s` reads from `stdin`, whereas `git shortlog -s` inside a cron job or CI step with closed/redirected `stdin` will immediately exit with 0 lines or block. Always specify `HEAD` or a range.
3. **`--no-use-mailmap` for raw forensics.** When debugging an unauthorized or spoofed commit email, `.mailmap` can mask the raw header stored in the commit object. Pass `git shortlog --no-use-mailmap -e HEAD` to inspect unmapped headers.
