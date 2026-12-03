---
title: Three-Way Merge
---

# Three-Way Merge Explained

Merging two diverged branches cannot work by comparing only the two branch tips (`ours` and `theirs`). If line 12 of `server.go` says `timeout = 30` on `main` and `timeout = 60` on `feature/timeouts`, a two-way diff shows that the two branches disagree—but gives no way to know whether `main` changed `30` from `10`, `feature` changed `10` to `60`, or `main` deleted a line that `feature` kept. A **three-way merge** resolves that ambiguity by introducing a third snapshot: the **merge base**.

![Comparison of three-way merge commit preserving branch topology versus linear rebase replay](../../../images/diagram-vcs-merge-vs-rebase.svg)

## Finding the Merge Base

The merge base is the lowest common ancestor (LCA) of the two branch tips in the commit DAG. You can inspect it directly with `git merge-base`:

```bash
git merge-base main feature/timeouts
```

```text
b71e9a4c2d08f1...
```

Given three commits—**Base** ($B$), **Ours** ($O$, current `HEAD`), and **Theirs** ($T$, the branch being merged)—Git evaluates each file and each hunk by comparing $(B \to O)$ against $(B \to T)$.

## The Three-Way Decision Table

For any given region (file existence, file mode, or line range), the three-way merge algorithm applies deterministic rules:

| Base ($B$) | Ours ($O$) | Theirs ($T$) | Result | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `v1` | `v1` | `v1` | `v1` | Unchanged on both sides |
| `v1` | `v2` | `v1` | `v2` | Changed only in Ours |
| `v1` | `v1` | `v2` | `v2` | Changed only in Theirs |
| `v1` | `v2` | `v2` | `v2` | Identical change on both sides |
| `v1` | `v2` | `v3` | **Conflict** | Both sides modified differently |
| `v1` | *(deleted)* | `v1` | *(deleted)* | Deleted only in Ours |
| `v1` | *(deleted)* | `v2` | **Conflict** | Modify/delete conflict |
| *(absent)* | `newA` | *(absent)* | `newA` | Added only in Ours |
| *(absent)* | `newA` | `newB` | **Conflict** | Add/add conflict at same path |

Because Git stores full tree snapshots per commit rather than delta chains as its primary abstraction, computing `diff(B, O)` and `diff(B, T)` is fast and independent of how many commits occurred along either branch.

## Concrete Walkthrough in the Terminal

This runnable script builds a diverged repository and demonstrates how three-way merging combines non-overlapping edits while flagging overlapping ones:

```bash
git init /tmp/three-way-demo && cd /tmp/three-way-demo

cat <<'EOF' > config.yaml
host: localhost
port: 8080
timeout: 10s
retries: 3
EOF
git add config.yaml && git commit -m "B: initial config"

git switch -c feat/timeout
sed -i 's/timeout: 10s/timeout: 30s/' config.yaml
git commit -am "T: raise timeout to 30s"

git switch main
sed -i 's/port: 8080/port: 9090/' config.yaml
git commit -am "O: change port to 9090"

git merge feat/timeout --no-edit
cat config.yaml
```

Output of `cat config.yaml`:

```yaml
host: localhost
port: 9090
timeout: 30s
retries: 3
```

`port` changed only in $B \to O$, `timeout` changed only in $B \to T$, and `host` and `retries` were unchanged in both. `ort` merges both edits automatically and records a merge commit with two parents.

## Edge Cases in Three-Way Merging

### Criss-Cross Merges and Virtual Bases

When two long-lived branches cross-merge back and forth, `git merge-base --all A B` can return **more than one** lowest common ancestor:

```text
B0 <--- A1 <--- A2   (branch A)
  \    /  \    /
   \  /    \  /
    \/      \/
    /\      /\
   /  \    /  \
B1 <--- B2 <--- B3   (branch B)
```

Here both `A1` and `B1` are equally recent common ancestors of `A2` and `B3`. Git's `ort` strategy handles this by first merging `A1` and `B1` in memory into a **virtual merge base**, and then running the three-way merge against that virtual base.

### Renames and Directory Renames

Git does not store explicit "file renamed" metadata in commits. Instead, during a three-way merge, `ort` compares blob hashes and similarity scores between $B$ and $O$ and between $B$ and $T$. If `old/auth.go` in $B$ is renamed to `internal/auth.go` in $O$ while $T$ edits `old/auth.go`, Git detects the rename and applies $T$'s edits directly to `internal/auth.go`.

Similarly, if $O$ moves all files from `pkg/` to `internal/` and $T$ adds `pkg/metrics.go`, `ort`'s directory rename detection places `metrics.go` under `internal/metrics.go` (configurable via `merge.directoryRenames`).

### Semantic Conflicts (Clean Merge, Broken Build)

A three-way merge operates on text lines, not abstract syntax trees or type systems. Consider this classic failure mode:

- Branch $O$ renames a function `CalculateTax(amount)` to `ComputeTax(amount)` in `tax.go` and updates all existing callers.
- Branch $T$ adds a new caller `CalculateTax(total)` in `checkout.go`.

Because $O$ and $T$ touched different files, the three-way merge succeeds with **zero merge conflicts**—yet the merged tree fails to compile. Always run your test suite and compiler after every non-trivial merge, even when Git reports `Merge made by the 'ort' strategy`.

## Worktree-Free Merging with `git merge-tree`

Since Git 2.38, `git merge-tree --write-tree` performs a full `ort` three-way merge in the object database without modifying `HEAD`, the index, or the working tree:

```bash
git merge-tree --write-tree main feat/timeout
```

If the merge is clean, it prints the resulting root `tree` hash and exits `0`. If there are conflicts, it exits `1` and lists the conflicting paths and messages—useful in CI scripts to pre-check whether a PR merges cleanly without checking out branches.

> [!IMPORTANT]
> `git merge-tree` without `--write-tree` invokes the legacy trivial-merge mode, which lacks full `ort` behavior. Always pass `--write-tree` in modern scripts.
