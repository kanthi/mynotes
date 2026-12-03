---
title: Theory
---

# Theory: A Branch is a Name; a Merge is a Node with Two Parents

A Git branch is not a folder of files, a copy of the repository, or a sequence of diffs. Under `.git/refs/heads/`, a branch is a 41-byte file (40 hexadecimal characters plus a newline, or 65 bytes with SHA-256) containing the object ID of a single commit. Creating a branch allocates a pointer; deleting a branch removes a pointer; switching branches updates `HEAD` and reconciles the index and working tree with the target commit's tree object.

## Branches as Mutable Pointers in a Content-Addressed DAG

Every commit object stores three essential fields: a `tree` hash pointing to the root directory snapshot, zero or more `parent` commit hashes, and author/committer metadata. Because commit hashes are computed over those fields, commits are immutable. History grows only by appending new commit objects whose `parent` pointers reference existing commits.

```text
C0 <--- C1 <--- C2 <--- C3   (main)
                 \
                  C4 <--- C5 (feature/auth)
```

In this Directed Acyclic Graph (DAG):

- **Reachability defines branch membership.** A commit belongs to `feature/auth` if it is reachable by walking `parent` pointers backward from the commit referenced by `refs/heads/feature/auth`. Both `C0`, `C1`, and `C2` are reachable from `main` and from `feature/auth`.
- **Creating a branch is $O(1)$.** Running `git branch feature/auth` writes the 40-byte commit hash currently at `HEAD` into `.git/refs/heads/feature/auth` (or into `.git/packed-refs` / a reftable). No blobs or trees are duplicated.
- **`HEAD` selects the active pointer.** Normally `.git/HEAD` contains `ref: refs/heads/main`, making it a symbolic reference. When you run `git commit`, Git writes a new commit whose parent is the current `HEAD` target and advances `refs/heads/main` to the new commit hash.

> [!NOTE]
> Modern Git (2.45+) supports the `reftable` backend (`git init --ref-format=reftable`) alongside the traditional loose files and `packed-refs` backend. Regardless of storage format, the semantics are identical: a branch is a mutable reference to an immutable commit object.

### Inspecting Branch Pointers Directly

You can verify how Git stores branches by inspecting the plumbing layer in a temporary repository:

```bash
git init /tmp/branch-theory && cd /tmp/branch-theory
git commit --allow-empty -m "C0: root"
git branch feature/demo

git rev-parse main
git rev-parse feature/demo
cat .git/HEAD
cat .git/refs/heads/feature/demo
```

Both `rev-parse` calls print the exact same commit hash, and `.git/refs/heads/feature/demo` contains only that hash.

## Merges as Multi-Parent Commits

When two lines of development diverge from a common ancestor, integrating them requires combining their snapshots and recording that both histories contributed to the result. Git represents this integration as a **merge commit**: a commit object with two or more `parent` lines.

```text
C0 <--- C1 <--- C2 <--- C3 <---------- M   (main)
                 \                    /
                  C4 <--- C5 --------/     (feature/auth)
```

Inspecting `M` with `git cat-file -p M` reveals its structure:

```text
tree 9b2f8c...
parent <hash-of-C3>
parent <hash-of-C5>
author Alice <alice@example.com> 1764700000 +0000
committer Alice <alice@example.com> 1764700000 +0000

Merge branch 'feature/auth'
```

### Parent Order and First-Parent History

Parent ordering in a merge commit is not symmetric:

1. **First parent (`^1`)**: The branch you were on when you ran `git merge` (here `C3` on `main`).
2. **Second parent (`^2`)**: The branch you merged in (here `C5` from `feature/auth`).

Because `^1` always tracks the receiving branch's spine, `git log --first-parent main` reconstructs the linear integration timeline of `main` without descending into individual feature commits. CI/CD pipelines, release-note generators, and `git bisect --first-parent` rely on this invariant to isolate which pull request introduced a regression.

> [!IMPORTANT]
> Running `git merge main` while checked out on `feature/auth` and then fast-forwarding `main` to `feature/auth` swaps the parent order: `feature/auth` becomes `^1` and `main` becomes `^2`. That inversion breaks `--first-parent` auditing on `main`. Always merge feature branches *into* the integration branch, or rebase the feature branch before fast-forwarding.

## Why Fast-Forward and Three-Way Merges Differ

If `main` has not moved since `feature/auth` branched off (`C2` is still `main`), no divergence occurred. Moving `refs/heads/main` forward to `C5` (a **fast-forward**) produces no merge commit because `C2` is already a direct ancestor of `C5`.

If `main` advanced to `C3` while `feature/auth` advanced to `C5`, neither branch is an ancestor of the other. Git must locate their **merge base** (`C2`, the lowest common ancestor in the DAG), compute the tree differences from `C2` to `C3` and from `C2` to `C5`, combine those changes into a new tree, and record `M` with parents `C3` and `C5`.

## Failure Modes in Branching Theory

- **Confusing branch deletion with commit deletion**: Running `git branch -d feature/auth` removes only the pointer. Commits `C4` and `C5` remain in the object database until garbage collection (`git gc`) prunes unreachable objects after the reflog expiration window (90 days by default for reachable reflog entries, 30 days for unreachable ones).
- **Assuming branches isolate uncommitted work**: Uncommitted changes live in the working tree and index, not in a branch. Switching branches carries compatible dirty changes along with you unless they collide with files modified in the target branch.
- **Misinterpreting detached `HEAD`**: Checking out a commit hash or tag directly writes the raw hash into `.git/HEAD`. New commits created in this state advance `HEAD` without advancing any branch name, leaving them orphaned once you switch back to a named branch unless you create a branch or tag before leaving.
