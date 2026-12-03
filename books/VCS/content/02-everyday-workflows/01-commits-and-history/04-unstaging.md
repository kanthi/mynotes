---
title: Unstaging a File
---

# Unstaging an Added File

Staging a file with `git add` copies its working-tree contents into `.git/objects` as a blob and updates the index (`.git/index`) to point to that blob. Unstaging reverses only the index update: it restores the index entry to match `HEAD`—or removes the entry from the index entirely if the path did not exist in `HEAD`—while leaving the working tree untouched.

## `git restore --staged` vs. Legacy Commands

Since Git 2.23, `git restore --staged` is the standard command for unstaging files because it separates index restoration from branch switching (`git switch`).

```bash
# Unstage a single modified or newly added file (working tree is preserved)
git restore --staged src/config.yaml

# Unstage multiple paths or an entire directory
git restore --staged src/ tests/

# Unstage everything currently staged
git restore --staged .
```

Before `git restore`, teams used `git reset` and `git rm --cached`:

| Command | Effect on Index | Effect on Working Tree | Works on Unborn `HEAD`? |
| :--- | :--- | :--- | :--- |
| `git restore --staged <path>` | Resets entry to `HEAD` (or removes new file) | Untouched | No (`fatal: could not resolve 'HEAD'`) |
| `git reset HEAD -- <path>` | Resets entry to `HEAD` (or removes new file) | Untouched | No (`ambiguous argument 'HEAD'`) |
| `git rm --cached <path>` | Removes entry from index completely | Untouched | Yes |

> [!CAUTION]
> Omitting `--staged` turns `git restore <path>` into a destructive working-tree overwrite: Git replaces your uncommitted working-tree edits with the version from the index. Always verify `--staged` (or `-S`) before pressing Enter.

## Unstaging on an Unborn Branch (Initial Commit)

When a repository has no commits yet (`git status` reports `No commits yet`), `HEAD` does not resolve to a commit object. Running `git restore --staged` or `git reset HEAD --` fails immediately:

```bash
git init -q
printf "PORT=8080\n" > .env
git add .env
git restore --staged .env
```

```text
fatal: could not resolve 'HEAD'
```

Because `HEAD` does not exist yet, there is no tree to restore from. Use `git rm --cached` to remove the entry from the index while keeping the file on disk:

```bash
git rm --cached .env
```

```text
rm '.env'
```

Verify with `git status --short`:

```text
?? .env
```

The file is back in the untracked state (`??`), and your `.env` file remains intact in the working directory.

## Partial Unstaging with Patch Mode

When you stage an entire file with `git add` and realize one debug block or unrelated refactor slipped in, you do not need to unstage the whole file. Pass `-p` (`--patch`) to step through each staged diff hunk interactively:

```bash
git restore --staged -p src/server.go
```

Git displays each staged change (compared against `HEAD`) and prompts:

```text
Discard this hunk from index [y,n,q,a,d,s,e,?]?
```

- `y`: unstage this hunk (revert the index hunk to `HEAD`; keep it in the working tree).
- `n`: keep this hunk staged.
- `s`: split the hunk into smaller hunks when unrelated lines sit close together.
- `e`: manually edit the diff hunk in `$EDITOR` when `s` cannot split finely enough.
- `q`: quit and leave remaining hunks staged.

## Unstaging a Previously Committed File (`git rm --cached`)

`git restore --staged` and `git rm --cached` behave identically for a brand-new file that was never committed, but they differ sharply for a file already tracked in `HEAD`:

- `git restore --staged tracked.log` keeps `tracked.log` tracked in the index at its `HEAD` version.
- `git rm --cached tracked.log` stages the **deletion** of `tracked.log` from the repository at the next commit while keeping the file in your working directory.

Use `git rm --cached` when an environment file, build artifact, or local IDE config was committed by mistake in an earlier commit and you want Git to stop tracking it going forward:

```bash
# 1. Stop tracking the file in future commits without deleting it locally
git rm --cached .env.local

# 2. Ignore it so it stays untracked
printf ".env.local\n" >> .gitignore

# 3. Commit both the index removal and the ignore rule
git add .gitignore
git commit -m "chore: stop tracking .env.local and add to .gitignore"
```

> [!WARNING]
> `git rm --cached` only removes the file from future commits. The old blob remains in historical commits on the branch until history is rewritten and rotated if the file contained secrets.

## Common Failure Modes

### Unstaging a Rename Leaves a Split Pair

If you ran `git mv old.txt new.txt` and then unstage only `new.txt`, the index still holds the staged deletion of `old.txt`:

```bash
git mv old.txt new.txt
git restore --staged new.txt
git status --short
```

```text
 D old.txt
?? new.txt
```

Unstage both paths together so the index returns to a clean state (and move the file back on disk if you meant to cancel the rename):

```bash
git restore --staged old.txt new.txt
mv new.txt old.txt
```

### Newly Ignored Files Disappear from `git status`

If a path matches a rule in `.gitignore` and you force-added it with `git add -f build/app.bin`, running `git restore --staged build/app.bin` removes it from the index. Because it matches `.gitignore`, it will no longer appear under `Untracked files` in `git status`. To confirm it is still on disk, check with `ls -la build/app.bin` or `git status --ignored`.

### Attempting to Unstage Inside a Submodule or Sparse Checkout

In a repository using sparse checkout (`git sparse-checkout`), unstaging a path outside the cone can fail or warn if the path is marked `skip-worktree`. Inspect index flags with `git ls-files -v <path>` (a lowercase `s` prefix indicates `skip-worktree`) before modifying the index entry.

For how commits reference the index tree and how messages are revised after staging, see [Commit Anatomy](01-commit-anatomy.md) and [Amending Messages](03-amending-messages.md).
