---
title: Stash
---
# Stash Mechanics, Including Patch Stashes

`git stash` temporarily shelves uncommitted changes so you can switch branches, pull updates, or test a clean build without creating throwaway commits. Modern Git uses `git stash push` (the older `git stash save` subcommand is deprecated) and supports fine-grained control over untracked files, staged-only changes, pathspecs, and interactive hunks.

## Saving stashes with `git stash push`

Running `git stash` with no arguments is shorthand for `git stash push`. Always attach a descriptive message (`-m`) so you can identify what each entry contains later:

```bash
git stash push -m "wip: retry backoff calculation"
```

### Controlling what gets stashed

By default, `git stash push` saves only **tracked** modified and staged files, leaving untracked files untouched in the working tree. Use flags to narrow or expand the scope:

| Command | Tracked Modified | Staged (Index) | Untracked | Ignored |
| :--- | :---: | :---: | :---: | :---: |
| `git stash push` | Yes | Yes | No | No |
| `git stash push -u` (`--include-untracked`) | Yes | Yes | Yes | No |
| `git stash push -a` (`--all`) | Yes | Yes | Yes | Yes |
| `git stash push -S` (`--staged`, Git 2.35+) | No | Yes | No | No |

You can also restrict a stash to specific files or directories by appending `-- <pathspec>`:

```bash
git stash push -m "stash only config changes" -- config/ .env.example
```

> [!CAUTION]
> Be careful with `git stash push -a` (`--all`). It moves ignored files—including local `.env` secrets, `node_modules`, or `target/` build directories—into the stash and deletes them from your working tree. Prefer `-u` when you only need newly created source files.

## Patch stashing (`git stash push -p`)

When your working tree mixes two unrelated changes inside the same file—such as a bug fix you want to commit now and debug logging you want to set aside—use patch mode (`-p` / `--patch`):

```bash
git stash push -p -m "debug logging"
```

Git walks through each diff hunk interactively:
- `y`: Stash this hunk.
- `n`: Keep this hunk in the working tree.
- `s`: Split the current hunk into smaller hunks.
- `e`: Manually edit the hunk in your editor.
- `q`: Quit; stash the hunks selected so far and leave the rest.

> [!TIP]
> Combining `--keep-index` (`-k`) with `git stash push` lets you test only what you have staged: `git add -p`, then `git stash push -k -m "unstaged experiments"`, run your test suite against the clean staged state, commit, and `git stash pop` the rest back.

## Inspecting, applying, and popping

### Listing and inspecting stashes

```bash
git stash list
```

```text
stash@{0}: On feat/auth: debug logging
stash@{1}: On main: wip: retry backoff calculation
```

Show the diff of a stash before applying it:

```bash
# Summary of changed files
git stash show stash@{0}

# Full unified diff (add -u to include untracked files if stashed with -u)
git stash show -p -u stash@{0}
```

### `apply` vs `pop` and `--index`

- `git stash apply stash@{0}` restores the stashed changes into your working tree and **keeps** the entry in the stash stack.
- `git stash pop` restores the changes and **drops** `stash@{0}` only if the apply succeeds with zero conflicts. If conflicts occur, Git leaves `stash@{0}` intact so you do not lose work.

By default, `apply` and `pop` merge both the staged and working-tree parts of a stash back into the working tree as unstaged changes. To preserve which changes were staged:

```bash
git stash apply --index
```

If `git stash apply` hits conflicts on a branch that diverged too far from where you stashed, convert the stash directly into a new branch instead of forcing it onto `HEAD`:

```bash
git stash branch fix/from-stash stash@{0}
```

This creates `fix/from-stash` at the exact commit where the stash was created, applies the changes cleanly (including `--index`), and drops the stash entry.

## Recovering a dropped or cleared stash

If you accidentally ran `git stash drop` or `git stash clear`, the stash commit object remains in `.git/objects/` until `git gc` runs. Find dangling stash commits and inspect them:

```bash
git fsck --unreachable | awk '/commit/ {print $3}' | xargs git log --oneline -n 1 --no-walk
```

Look for commit messages starting with `WIP on <branch>:` or `On <branch>:`, then apply the recovered OID with `git stash apply <oid>`.

## Common failure modes

- **Running `git stash pop` on a dirty working tree**: Git refuses with `error: Your local changes to the following files would be overwritten by merge`. Stash or commit the current tree, or switch to a clean branch before popping.
- **Popping a stash onto the wrong branch**: Applying a stash created three weeks ago onto a refactored `main` produces unnecessary conflicts. Check `git stash list` for the originating branch name (`On feat/auth:`) or use `git stash branch`.
- **Using stashes as long-term storage**: Stashes have no remote backup and expire with reflogs. If work will sit for more than a day or two, commit it to a `wip/*` branch instead.

## Related chapters

- [Theory: Stash is Commits; a Tag is a Name Meant to Stay Put](00-theory.md)
- [Hands-on: Stash](04-hands-on-stash.md)
- [Stash Branch](05-stash-branch.md)
