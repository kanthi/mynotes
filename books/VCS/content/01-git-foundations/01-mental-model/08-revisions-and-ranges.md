---
title: Revisions and Ranges
---
# Revisions and Ranges

Every Git command that inspects history, diffs trees, or moves branches resolves human-readable revision expressions into 40-character SHA-1 (or 64-character SHA-256) object IDs. Understanding how Git parses single revisions, traverses the commit graph, and evaluates two-dot versus three-dot ranges prevents subtle mistakes when rebasing, cherry-picking, or reviewing pull requests.

## Single-Revision Specifiers

Git resolves a revision string through `git rev-parse` according to a fixed precedence order defined in `gitrevisions(7)`.

### Object Hashes and Reference Resolution

You can address any commit by its full hash or an unambiguous prefix (typically 7 to 12 hex characters; `core.abbrev` controls display length). When you pass a short name like `main` instead of a full ref path, Git searches these namespaces in order:

1. `.git/<refname>` (e.g., `HEAD`, `MERGE_HEAD`, `FETCH_HEAD`)
2. `.git/refs/<refname>`
3. `.git/refs/tags/<refname>`
4. `.git/refs/heads/<refname>`
5. `.git/refs/remotes/<refname>`
6. `.git/refs/remotes/<refname>/HEAD`

If both a tag `v1.0` and a branch `v1.0` exist, the tag wins because `refs/tags/` is checked before `refs/heads/`. Disambiguate explicitly with `heads/v1.0` or `refs/heads/v1.0`.

```bash
# Inspect exact resolution and disambiguate
git rev-parse HEAD
git rev-parse --symbolic-full-name main
git rev-parse refs/heads/v1.0 refs/tags/v1.0
```

### Symbolic Shortcuts and Reflog Selectors

| Syntax | Meaning | Example |
| :--- | :--- | :--- |
| `@` | Synonym for `HEAD` | `git show @` |
| `@{-N}` | Nth previous branch or commit checked out | `git switch @{-1}` |
| `branch@{upstream}` (`@{u}`) | Configured upstream tracking branch | `git log @{u}..HEAD` |
| `branch@{push}` | Target branch where `git push` would send commits | `git log @{push}..HEAD` |
| `ref@{N}` | Nth prior value of `ref` in local reflog | `git diff main@{1} main` |
| `ref@{time}` | Value of `ref` at a relative or absolute time | `git show HEAD@{2.hours.ago}` |

> [!NOTE]
> Reflog entries (`@{N}`, `@{yesterday}`) are strictly local to your repository and expire according to `gc.reflogExpire` (90 days by default for reachable commits, 30 days for unreachable commits). Shallow clones and freshly cloned repositories start with only a single reflog entry.

## Ancestry Traversal: Tilde (`~`) vs Caret (`^`)

Merge commits have two or more parents, which means walking backward in history requires distinguishing between **generations along the first parent** and **selecting a specific parent**.

- **`rev~N`** steps back `N` generations, always following the **first parent** (`^1`). `HEAD~` is shorthand for `HEAD~1`.
- **`rev^N`** selects the **Nth parent** of `rev` in a single generation step. `HEAD^` is shorthand for `HEAD^1`. `rev^0` does not step back; it dereferences a tag object to the commit it points to.

```text
G   (HEAD, merge commit: 1st parent = F, 2nd parent = E)
|\
F E
| |
D C
|/
B
|
A
```

Given the graph above:

- `HEAD^1` (or `HEAD~1`) resolves to `F`.
- `HEAD^2` resolves to `E`.
- `HEAD~2` resolves to `D` (first parent twice: `G -> F -> D`).
- `HEAD^2~1` resolves to `C` (second parent of `G`, then first parent of `E`).
- `HEAD~3` and `HEAD^2~2` both resolve to `B`.

### Dereferencing to Trees, Blobs, and Commit Messages

Revision suffixes can also target non-commit objects or search commit messages:

```bash
# Inspect the tree object or a specific file blob at a revision
git show HEAD^{tree}
git show main:src/main.go

# Dereference an annotated tag to its underlying commit
git rev-parse v2.4.0^{commit}

# Find the most recent commit reachable from HEAD matching a regex
git show 'HEAD^{/fix race condition}'

# Find the most recent commit across ALL refs matching a regex
git show ':/refactor auth'
```

During a merge conflict, the index holds up to four stages for a conflicted path, addressable with `:N:path`:

- `:1:path` — common ancestor (base)
- `:2:path` — `HEAD` / ours
- `:3:path` — incoming / theirs

## Revision Ranges

A revision range specifies a **set of commits** by set-difference on the DAG, not a linear interval of timestamps.

### Reachability and Exclusion (`^A B` and `A..B`)

Every commit `B` by itself represents the set of all commits reachable from `B` (including `B`). Prefixing a commit with `^` excludes it and all of its ancestors:

```bash
# Commits reachable from feature, excluding anything reachable from main
git log ^main feature

# Equivalent two-dot shorthand
git log main..feature
```

You can exclude multiple branches at once: `git log topic ^main ^release-1.0` lists commits on `topic` that are in neither `main` nor `release-1.0`.

### Symmetric Difference (`A...B`)

The three-dot syntax `A...B` selects commits reachable from **either** `A` or `B`, **excluding** commits reachable from both (their merge base(s)).

```bash
# Show commits unique to main or unique to feature
git log --oneline --left-right --graph main...feature
```

In `--left-right` output, commits reachable only from the left side (`main`) are prefixed with `<`, and commits reachable only from the right side (`feature`) are prefixed with `>`. Add `--cherry-pick` (or `--cherry-mark`) to omit or mark commits on one side that introduce an identical patch already present on the other side.

### Parent-Set Shorthands (`^@`, `^!`, `^-N`)

- `rev^@` expands to **all parents** of `rev`. `git log M^@` shows all ancestors of `M` except `M` itself.
- `rev^!` expands to `rev` followed by `^parent` for every parent of `rev`—meaning **only `rev` itself** (useful for inspecting a single merge commit in `git log` or `git rev-list`).
- `rev^-N` excludes the Nth parent of `rev` (`M^-1` is equivalent to `M^1..M`).

## Critical Distinction: `log` vs `diff` Ranges

The same `..` and `...` operators mean completely different things to `git log` (which operates on **commit sets**) versus `git diff` (which compares **two tree snapshots**).

| Expression | `git log` Behavior | `git diff` Behavior |
| :--- | :--- | :--- |
| `A..B` | Commits reachable from `B` and not `A` | Diff between tree `A` and tree `B` (identical to `git diff A B`) |
| `A...B` | Symmetric difference: commits in `A` or `B`, not both | Diff from the merge base of `A` and `B` to `B` (`git diff $(git merge-base A B) B`) |

> [!WARNING]
> Running `git diff main..feature` compares the current tip of `main` against `feature`, which includes unrelated changes made on `main` since `feature` branched off. To preview what a pull request from `feature` into `main` actually changes, use `git diff main...feature`.

For a deeper look at two-dot and three-dot inspection workflows, see [Two-Dot and Three-Dot Ranges](../04-inspecting-history/02-ranges-two-dot-three-dot.md).

## Runnable Example: Exploring a Branching DAG

Run the following script in a temporary directory to build a small DAG with a merge commit and test every operator:

```bash
mkdir -p /tmp/git-revisions-demo && cd /tmp/git-revisions-demo
git init -b main
echo "v1" > app.txt && git add app.txt && git commit -m "base"
echo "v2" >> app.txt && git commit -am "main work"

git switch -c feature HEAD~1
echo "feat" > feat.txt && git add feat.txt && git commit -m "feat work 1"
echo "feat2" >> feat.txt && git commit -am "feat work 2"

git switch main
git merge --no-ff feature -m "merge feature"

# Compare ancestry operators
git rev-parse --short HEAD^1 HEAD^2 HEAD~2 HEAD^2~1

# Compare log vs diff range semantics
git log --oneline main~1..feature
git log --oneline --left-right main~1...feature
git diff --stat main~1...feature
```

## Common Failure Modes

- **Shell quoting errors**: In `zsh`, `^` is an extended glob negation operator, and in `bash`/`zsh`, `{...}` triggers brace expansion. Always quote expressions containing `^`, `~`, or `@{...}` (for example, `git show 'HEAD^2'` or `git diff 'main@{1}'`).
- **Missing upstream on `@{u}`**: Running `git log @{u}..HEAD` fails with `fatal: no upstream configured for branch '...'` until you set one with `git branch -u origin/main` or `git push -u origin <branch>`.
- **Multiple merge bases in `git diff A...B`**: In criss-cross merge topologies where two branches share more than one lowest common ancestor, `git diff A...B` warns and uses only the first merge base returned by `git merge-base`. Inspect all merge bases with `git merge-base --all A B`.
- **Ambiguous short SHAs**: A 4-character or 7-character hash prefix that worked last month can become ambiguous as the repository grows, causing scripts to fail with `fatal: ambiguous argument`. Use full hashes or `--abbrev-commit` in automation, and `git rev-parse --verify` to validate inputs.
