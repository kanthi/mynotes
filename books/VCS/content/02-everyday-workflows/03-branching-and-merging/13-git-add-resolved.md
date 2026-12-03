---
title: git add --resolved for Conflict Markers
---

# git add --resolved for Conflict Markers

Staging a conflicted file with `git add <path>` clears its unmerged index stages (`1`, `2`, `3`) and promotes the working-tree file to stage `0` without checking its contents. If a conflict marker (`<<<<<<<`, `=======`, `>>>>>>>`, or diff3's `|||||||`) was left behind anywhere in the file, Git commits the broken markers silently. Introduced in Git 2.56, `git add --resolved` prevents this by scanning unmerged paths for remaining conflict markers and refusing to stage anything if any marker is found.

## Exact Semantics and Guarantees

When you run `git add --resolved [<pathspec>...]`:

1. **Scope**: It targets only **unmerged paths** (index stages `1`–`3`) matching `<pathspec>`, or all unmerged paths if no `<pathspec>` is given. Already-clean modified files are not touched.
2. **Marker scan**: For each matching unmerged path present in the working tree, Git checks whether conflict markers remain.
3. **Non-text resolutions**: Unmerged binary files and unmerged file deletions (`git rm` or deleted in the working tree) without conflict markers are staged as resolved.
4. **All-or-nothing atomicity**: If *any* matching unmerged path still contains conflict markers, `git add --resolved` exits with a fatal error and **refuses to stage any files**.

> [!IMPORTANT]
> Because `git add --resolved` is atomic across all matched paths, you never end up in a half-staged state where three files are marked resolved and the fourth failed. Either every matched unmerged path is clean and staged, or the index remains untouched.

## Usage Patterns

### Resolving an Entire Conflict Pass

After editing all conflicted files in your editor:

```bash
git add --resolved
```

If every unmerged path is clean, all of them move to stage `0` and you can immediately run `git commit` or `git rebase --continue`.

### Resolving Specific Files Incrementally

When resolving a multi-file conflict in batches, pass explicit pathspecs:

```bash
git add --resolved -- src/api/handler.go src/api/router.go
```

Only those two paths are checked and staged; other unmerged paths under `docs/` remain unmerged until you resolve them.

### Flag Restrictions

`git add --resolved` cannot be combined with `-u` (`--update`) or `-A` (`--all`):

```bash
git add -u --resolved
# fatal: option '--resolved' cannot be used with '-u' or '-A'
```

## Runnable Verification

Run this script to observe `git add --resolved` refusing to stage when one of two conflicted files still has markers, and then atomically staging both once fixed:

```bash
#!/usr/bin/env bash
set -euo pipefail

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"

git init -b main -q
git config user.email "dev@example.com"
git config user.name "Dev"

printf "a=1\n" > a.txt
printf "b=1\n" > b.txt
git add a.txt b.txt && git commit -qm "base"

git switch -c feat -q
printf "a=2\n" > a.txt
printf "b=2\n" > b.txt
git commit -qam "feat"

git switch main -q
printf "a=3\n" > a.txt
printf "b=3\n" > b.txt
git commit -qam "main"

git merge feat || true

# Resolve only a.txt; leave markers in b.txt
printf "a=3\n" > a.txt

echo "=== Attempt 1: b.txt still has markers ==="
git add --resolved || true

echo "=== Index still has both files unmerged ==="
git ls-files -u

# Now resolve b.txt
printf "b=3\n" > b.txt

echo "=== Attempt 2: all markers removed ==="
git add --resolved
git status --short
```

Output on Attempt 1:

```text
fatal: the following paths still have conflict markers:
	b.txt
```

`git ls-files -u` confirms that `a.txt` was **not** staged on Attempt 1 despite being clean. On Attempt 2, both `a.txt` and `b.txt` are staged cleanly (`M  a.txt`, `M  b.txt`).

## Comparison with `git diff --check`

| Tool | Checks | Stages Files | Scope |
| --- | --- | --- | --- |
| `git add --resolved` | Conflict markers on unmerged paths | Yes (atomically, if clean) | Unmerged paths only |
| `git diff --check` | Conflict markers *and* whitespace errors | No | All working-tree or staged diffs |

Using `git add --resolved` during conflict resolution and `git diff --cached --check` in a `pre-commit` hook provides defense in depth.

## Failure Modes and Edge Cases

- **Literal marker strings in documentation or tests**: A Markdown file or unit test fixture that legitimately contains a line starting with `<<<<<<<` or `>>>>>>>` (for example, documentation about Git conflicts) will trigger `git add --resolved` to refuse staging. Stage such files explicitly with `git add <path>` after verifying the diff.
- **Semantic errors without markers**: `git add --resolved` only verifies the *absence of conflict markers*—it cannot detect duplicate imports, broken syntax from a mis-edited hunk, or failing tests. Always run your build and test suite before committing the merge.
- **Unmodified tracked files not included**: `git add --resolved` only stages *unmerged* paths. If you also edited a non-conflicting file during conflict resolution to adapt an API signature, stage that file separately with `git add <other-file>` or `git add -u`.
