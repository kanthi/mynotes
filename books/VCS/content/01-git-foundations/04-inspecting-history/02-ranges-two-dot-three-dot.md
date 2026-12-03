---
title: Two-dot and three-dot ranges
---

# Two-dot and three-dot ranges

Revision ranges (`A..B` and `A...B`) are used across `git log`, `git diff`, `git rev-list`, and `git cherry-pick`. However, **`git log` and `git diff` interpret the exact same dot syntax differently**: `git log` operates on sets of commits in the DAG, whereas `git diff` compares filesystem snapshots (trees).

## Range Semantics in `git log`

Given two branches `main` and `feature` that diverged from a common ancestor `C2`:

```text
      C1 ─── C2 ─── C3 ─── C4   (main)
               \
                D1 ─── D2       (feature)
```

### Two-Dot Range (`A..B`)

`git log main..feature` means: **commits reachable from `feature`, excluding commits reachable from `main`** (`feature \ main`).

- `git log main..feature` returns `D2`, `D1`.
- `git log feature..main` returns `C4`, `C3`.

`A..B` is shorthand for `^A B` (or `B --not A`). If you omit one side, Git substitutes `HEAD` (`main..` means `main..HEAD`; `..feature` means `HEAD..feature`).

### Three-Dot Range (`A...B`)

`git log main...feature` computes the **symmetric difference**: commits reachable from **either** `main` or `feature`, excluding commits reachable from **both** (`(main ∪ feature) \ (main ∩ feature)`).

- `git log main...feature` returns `C4`, `C3`, `D2`, `D1`.

Combine three-dot ranges with `--left-right` and `--cherry-pick` to audit divergence between branches:

```bash
# Prefix commits with < (main) or > (feature), hiding cherry-picked duplicates
git log --oneline --left-right --cherry-pick main...feature
```

```text
< c401a2b (main) bump dependency version
< c398f10 (main) fix typo in README
> d211e04 (feature) add rate limiter middleware
> d104b99 (feature) wire limiter config
```

## Range Semantics in `git diff`

`git diff` compares **two tree snapshots**, not a list of commits. Consequently, `git diff` reinterprets two-dot and three-dot syntax:

| Command | Equivalent Expansion | What It Shows |
| :--- | :--- | :--- |
| `git diff A..B` | `git diff A B` | Direct snapshot difference between tip `A` and tip `B` |
| `git diff A...B` | `git diff $(git merge-base A B) B` | Changes on `B` since it diverged from `A` (PR diff) |

### Why `git diff main..feature` Misleads You

Using the DAG above, `git diff main..feature` compares snapshot `C4` directly against snapshot `D2`. Any commits landed on `main` after `C2` (`C3`, `C4`) appear in **reverse**—files added in `C3` show up as deleted in `git diff main..feature`, even though `feature` never touched them.

`git diff main...feature` automatically resolves `git merge-base main feature` (`C2`) and diffs `C2` against `D2`. That isolates **only** the changes introduced on `feature`, matching what GitHub and GitLab pull requests display.

## Runnable Verification

```bash
mkdir -p /tmp/range-lab && cd /tmp/range-lab
git init -q -b main
echo "base" > base.txt && git add base.txt && git commit -q -m "C2: base"

git checkout -q -b feature
echo "feat" > feat.txt && git add feat.txt && git commit -q -m "D1: add feat.txt"

git checkout -q main
echo "main-only" > main.txt && git add main.txt && git commit -q -m "C3: add main.txt"

echo "--- git log main..feature ---"
git log --oneline main..feature

echo "--- git log --left-right main...feature ---"
git log --oneline --left-right main...feature

echo "--- git diff --stat main..feature (includes C3 in reverse!) ---"
git diff --stat main..feature

echo "--- git diff --stat main...feature (PR diff: only D1) ---"
git diff --stat main...feature
```

```text
--- git log main..feature ---
... D1: add feat.txt
--- git log --left-right main...feature ---
< ... C3: add main.txt
> ... D1: add feat.txt
--- git diff --stat main..feature (includes C3 in reverse!) ---
 feat.txt | 1 +
 main.txt | 1 -
 2 files changed, 1 insertion(+), 1 deletion(-)
--- git diff --stat main...feature (PR diff: only D1) ---
 feat.txt | 1 +
 1 file changed, 1 insertion(+)
```

## Summary Cheat Sheet and Failure Modes

- **Checking unmerged commits before `git merge` or `git push`**: `git log origin/main..HEAD` (two dots).
- **Reviewing a pull request diff locally**: `git diff origin/main...HEAD` (three dots).
- **Finding commits on either branch not in the other**: `git log --left-right origin/main...HEAD` (three dots).

> [!WARNING]
> If `main` and `feature` have **multiple merge bases** (a criss-cross merge), `git diff main...feature` warns `refusing to run with multiple merge bases` or picks one base arbitrarily depending on Git version. Resolve explicitly with `git diff $(git merge-base main feature) feature`.
