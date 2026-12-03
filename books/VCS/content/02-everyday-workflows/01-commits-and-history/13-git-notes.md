---
title: git notes — Annotations outside the Tree
---
# git notes — Annotations outside the Tree

Commit objects in Git are content-addressed and immutable: changing a commit message or adding a trailer changes the commit hash, invalidating signatures and breaking downstream histories. `git notes` solves this by storing arbitrary metadata in separate blob objects referenced by an independent ref namespace (`refs/notes/*`), attaching annotations to commits without modifying the commits themselves.

## How Notes Are Stored

Notes live outside the working tree and outside `refs/heads/*`. By default, Git stores them under `refs/notes/commits`.

- Each `refs/notes/<namespace>` ref points to a commit object in its own independent DAG.
- That note commit's root tree maps target commit object IDs (their full 40-character SHA-1 or 64-character SHA-256 hex strings, sometimes sharded into subdirectories in large repositories) to blob objects containing the note text.
- Because the target commit object is never touched, its hash, parent pointers, and GPG/SSH signature remain intact.

Inspecting the notes ref directly with plumbing commands reveals this structure:

```bash
git ls-tree -r refs/notes/commits
```

## Core Commands

| Command | Action |
| :--- | :--- |
| `git notes add -m "<text>" [<commit>]` | Attach a new note to `<commit>` (defaults to `HEAD`); fails if a note already exists unless `-f` is passed. |
| `git notes append -m "<text>" [<commit>]` | Append a paragraph to an existing note, or create one if none exists. |
| `git notes edit [<commit>]` | Open `$EDITOR` to create or edit the note for `<commit>`. |
| `git notes show [<commit>]` | Print the note attached to `<commit>`. |
| `git notes list [<commit>]` | Print `<note-blob-oid> <target-commit-oid>` pairs (or `<note-blob-oid>` for a single commit). |
| `git notes copy <from> <to>` | Copy the note from one commit to another (useful after manual cherry-picks or squashes). |
| `git notes remove [<commit>]` | Delete the note for `<commit>` by creating a new commit on the notes ref. |
| `git notes prune` | Remove notes pointing to unreachable/garbage-collected commits. |

To view notes inline during history inspection:

```bash
git log --show-notes="*" -n 5
```

## Multiple Namespaces for Structured Metadata

Storing everything in `refs/notes/commits` mixes human commentary with automated metadata. Instead, isolate distinct concerns into separate note refs using `--ref=<name>` (which resolves relative to `refs/notes/`):

```bash
# Attach CI build provenance
git notes --ref=ci add -m "pipeline=gh-actions run_id=9841221 artifact=sha256:abc123" HEAD

# Attach post-merge incident link
git notes --ref=incidents add -m "INC-2026-041: reverted in hotfix/882" a1b2c3d

# Display specific namespaces in git log
git log --notes=ci --notes=incidents -n 5
```

Configure Git to display custom namespaces automatically:

```bash
git config --add notes.displayRef "refs/notes/ci"
git config --add notes.displayRef "refs/notes/incidents"
```

> [!NOTE]
> `core.notesRef` sets the single default namespace for `git notes` write commands (overridden by `GIT_NOTES_REF` or `--ref`). `notes.displayRef` accepts multiple values (or globs like `refs/notes/*`) for read-only display in `git log` and `git show`.

## Sharing Notes Across Remotes

`git push` and `git fetch` do **not** transfer `refs/notes/*` by default. Teams that rely on notes for CI provenance or audit trails must push and fetch them explicitly.

```bash
# Push all note namespaces to origin
git push origin "refs/notes/*"

# Fetch all note namespaces from origin
git fetch origin "refs/notes/*:refs/notes/*"
```

To fetch notes automatically on every `git fetch` or `git pull`, add a secondary fetch refspec to `.git/config`:

```bash
git config --add remote.origin.fetch "+refs/notes/*:refs/notes/*"
```

> [!WARNING]
> Using `+refs/notes/*:refs/notes/*` with a leading `+` force-overwrites your local note refs on fetch. If multiple engineers or CI runners edit the same note namespace concurrently, omit `+` and resolve divergence with `git notes merge` instead.

## Merging Divergent Notes

Because `refs/notes/<namespace>` is a Git branch, concurrent edits on two machines cause non-fast-forward push rejections. Resolve them with `git notes merge`:

```bash
git fetch origin refs/notes/ci:refs/notes/origin-ci
git notes --ref=ci merge -s cat_sort_uniq refs/notes/origin-ci
git push origin refs/notes/ci
```

Available merge strategies (`-s`):

- `manual`: writes conflicting notes to `.git/NOTES_MERGE_WORKTREE` for hand-editing, finalized with `git notes merge --commit`.
- `ours` / `theirs`: keeps one side's note on conflict.
- `union`: concatenates both notes, separated by a blank line.
- `cat_sort_uniq`: concatenates lines, sorts them, and removes duplicates (ideal for structured key-value lines or tag lists).

## Preserving Notes Across Rebase and Amend

When you run `git commit --amend` or `git rebase`, the commit hash changes, which leaves the original note attached to the old (now unreachable) commit unless Git is configured to copy notes forward:

```bash
git config notes.rewriteRef "refs/notes/*"
git config notes.rewriteMode concatenate
```

With `notes.rewriteRef` set, `git commit --amend` and `git rebase` automatically copy notes from the old commits to the rewritten commits. `notes.rewriteMode` controls collisions when the target commit already has a note (`overwrite`, `concatenate`, or `ignore`).

## Runnable Example

This script creates a repository, attaches structured CI metadata in `refs/notes/ci`, enables `notes.rewriteRef`, amends the commit, and verifies that the note follows the rewritten commit without altering its tree.

```bash
#!/usr/bin/env bash
set -euo pipefail

workdir=$(mktemp -d)
cd "$workdir"
git init -q -b main

echo "service=billing" > config.env
git add config.env
git commit -q -m "feat: add billing config"

# Enable automatic note copying on rewrite
git config notes.rewriteRef "refs/notes/*"
git config notes.rewriteMode concatenate

# Attach note in custom namespace
git notes --ref=ci add -m "build=green coverage=94.2%" HEAD

echo "=== Before amend ==="
git log -1 --notes=ci --format="%h %s%n%N"

# Amend commit message; note should follow to the new SHA
git commit -q --amend -m "feat: add billing service config"

echo "=== After amend ==="
git log -1 --notes=ci --format="%h %s%n%N"
```

## Production Use Cases and Failure Modes

- **Signed-commit provenance:** Append CI test results, SBOM hashes, or release approvals after a commit is signed and merged without invalidating the author's cryptographic signature.
- **Post-merge incident annotations:** Link a merged commit to an incident ticket or revert commit without rewriting protected `main` history.
- **Failure mode — invisible notes:** Because Git does not push or fetch `refs/notes/*` by default, local annotations are invisible to teammates and CI unless fetch/push refspecs are explicitly configured.
- **Failure mode — lost notes on rebase:** Without `notes.rewriteRef`, rebasing orphans notes on unreachable commits until `git gc` collects them. Always set `notes.rewriteRef` in repositories where notes are part of the workflow.
- **Failure mode — hosting UI visibility:** Most web forges (GitHub, GitLab) do not render `refs/notes/*` in their pull request UIs; treat `git notes` as CLI, CI, and audit-pipeline metadata rather than a replacement for PR comments.

## Related Chapters

- [Trailers and Mailmap](08-trailers-and-mailmap.md)
- [Refspecs](../06-remotes/07-refspecs.md)
- [Cleanup and Maintenance](../07-stash-tags-cleanup/03-cleanup.md)
