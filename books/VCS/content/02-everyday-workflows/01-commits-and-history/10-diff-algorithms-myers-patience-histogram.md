---
title: Git Diff Algorithms — myers, patience, histogram
---

# Git Diff Algorithms — myers, patience, histogram

Git stores snapshots (trees and blobs), not deltas. Every time you run `git diff`, `git show`, or `git log -p`, Git computes a line-by-line edit script on the fly between two blob snapshots. The choice of diff algorithm determines *which* matching lines Git pairs together—and when code contains repeated braces, blank lines, or boilerplate, a poor algorithm produces unreadable, interleaved hunks.

## Why Minimal Edit Distance Fails on Structured Code

Consider inserting a new helper function right before an existing function in a Go or C file. Both functions end with a closing brace `}` and a blank line. Pure shortest-edit-script algorithms treat every `}` as equally valid to match, so they frequently pair the *old* function's closing brace with the *new* function's closing brace, splitting the diff across function boundaries:

```text
  func existing() {
-     return 1
+     return 2
+ }
+
+ func added() {
+     return 3
  }
```

Both versions have the exact same edit distance (same number of `+` and `-` lines), yet the hunk above hides the real boundary between `existing()` and `added()`.

## Comparing Git's Four Diff Algorithms

Git ships four built-in diff algorithms selectable via `--diff-algorithm=<name>` or `diff.algorithm`:

| Algorithm | Core Strategy | Strengths | Weaknesses |
| :--- | :--- | :--- | :--- |
| `myers` (default) | Greedy Eugene Myers O(ND) shortest edit script | Fast; guaranteed minimal edit script | Matches common boilerplate (`}`, blank lines) across unrelated blocks |
| `minimal` | Myers with extra pass to guarantee absolute minimum edit script | Slightly smaller patches on pathological inputs | Slower than `myers`; same brace-shifting readability issue |
| `patience` | Bram Cohen's algorithm: finds lines occurring **once** in both files (unique anchors), aligns them via Longest Common Subsequence, then recurses between anchors | Cleanly aligns function signatures and structural blocks | Falls back to standard LCS when no unique lines exist in a region |
| `histogram` | Refines `patience` by building a frequency histogram of all lines and anchoring on the **lowest-frequency** common lines first | Faster than `patience`; handles regions with no unique lines gracefully | Slightly more memory for line-frequency tables (negligible in practice) |

## Runnable Comparison: `myers` vs. `histogram`

Reproduce the brace-shifting artifact in `/tmp/vcs-diff-algo`:

```bash
mkdir -p /tmp/vcs-diff-algo
cd /tmp/vcs-diff-algo
git init -q

cat <<'EOF' > handler.go
package main

func alpha() int {
	x := 1
	return x
}
EOF
git add handler.go
git commit -qm "add alpha"

cat <<'EOF' > handler.go
package main

func validate() bool {
	return true
}

func alpha() int {
	x := 1
	return x
}
EOF
```

Compare `myers` against `histogram`:

```bash
git diff --diff-algorithm=myers
```

```diff
 func alpha() int {
-	x := 1
-	return x
+	return true
 }
+
+func alpha() int {
+	x := 1
+	return x
+}
```

`myers` matched `func alpha() int {` only to delete its body and re-insert `func alpha()` below. Now run `histogram`:

```bash
git diff --diff-algorithm=histogram
```

```diff
+func validate() bool {
+	return true
+}
+
 func alpha() int {
 	x := 1
 	return x
 }
```

`histogram` anchored on `func alpha() int {` (which appears once) and kept the entire `alpha` function intact, showing `validate()` cleanly as a single insertion.

## Recommended 2025–2026 Configuration

`histogram` is strictly superior to `myers` for code review and merge readability with negligible CPU overhead. Set it globally alongside moved-code coloring and mnemonic prefixes:

```bash
git config --global diff.algorithm histogram
git config --global diff.colorMoved default
git config --global diff.mnemonicPrefix true
```

- `diff.algorithm histogram`: applies to `git diff`, `git show`, and `git log -p`.
- `diff.colorMoved default`: highlights relocated blocks in distinct colors so refactors are not mistaken for deletions and rewrites.
- `diff.mnemonicPrefix true`: replaces generic `a/` and `b/` path prefixes with `i/` (index), `w/` (working tree), `c/` (commit), and `o/` (object).

## Impact on Merges and Rebases

Modern Git's default merge backend (`ort`, default since Git 2.34) uses histogram-style heuristics internally to align blocks during three-way merges. When invoking `git merge` or `git rebase` on files with heavy structural reordering, you can also explicitly pass the algorithm to the merge strategy:

```bash
git merge -X diff-algorithm=histogram feature/refactor
```

Aligning on low-frequency structural lines reduces false conflicts when two branches insert adjacent functions or configuration stanzas in the same file.

## Failure Modes

### Expecting Diff Algorithms to Change Repository History

`diff.algorithm` is purely a presentation and merge-resolution heuristic. Changing it does not alter commit hashes, stored blobs, or `git patch-id` semantics when patches are applied cleanly.

### Generating Patches for Strict `diff` Consumers

If an automated downstream tool parses unified diffs or expects identical hunk boundaries to GNU `diff -u` (which uses Myers), pass `--diff-algorithm=myers` explicitly in scripts so local user config does not alter script output:

```bash
git diff --no-ext-diff --diff-algorithm=myers HEAD~1 HEAD
```

### Cleanup

```bash
cd ~
rm -rf /tmp/vcs-diff-algo
```

See [Reading a Commit with git show](09-git-show.md) for combining diff flags with commit inspection.
