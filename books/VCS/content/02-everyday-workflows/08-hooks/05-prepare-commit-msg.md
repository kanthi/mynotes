---
title: prepare-commit-msg
---

# prepare-commit-msg

`prepare-commit-msg` runs after Git constructs the default commit message and **before** your text editor opens (or before `commit-msg` runs when `-m` is passed). Its purpose is to populate or transform the draft message—such as injecting a ticket ID from the branch name or adding a sign-off—while leaving the user free to edit the result.

## Invocation Arguments

Git passes one to three positional arguments to `prepare-commit-msg`:

| Argument | Meaning | Possible values |
|----------|---------|-----------------|
| `$1` | Path to the commit message file | Usually `.git/COMMIT_EDITMSG` (or `.git/MERGE_MSG`) |
| `$2` | Source of the initial message (optional) | `message` (`-m`/`-F`), `template` (`-t`), `merge`, `squash`, `commit` (`-c`/`-C`/`--amend`), or empty (interactive editor) |
| `$3` | Commit SHA-1 (optional) | Set only when `$2` is `commit` (for example, `git commit --amend`) |

> [!IMPORTANT]
> Because `$2` and `$3` are omitted when you run a plain `git commit` with no flags, referencing `$2` directly under `set -u` (`nounset`) will crash the script. Always use parameter expansion with defaults: `msg_source="${2:-}"` and `commit_sha="${3:-}"`.

## Production Example: Auto-Prepending a Ticket Key

A common workflow extracts an issue key (like `ENG-412`) from branch names such as `feat/ENG-412-rate-limiter` and prepends `[ENG-412] ` to the first line of the commit message. To avoid corrupting merges, squashes, or amends, the hook must skip runs where `$2` is `merge`, `squash`, or `commit`, and avoid duplicating the prefix if it is already present:

```bash
#!/usr/bin/env bash
set -euo pipefail

msg_file="$1"
msg_source="${2:-}"

# Do not rewrite merge, squash, or amended commit messages.
case "$msg_source" in
  merge|squash|commit)
    exit 0
    ;;
esac

branch="$(git symbolic-ref --quiet --short HEAD || true)"
if [[ -z "$branch" ]]; then
  # Detached HEAD (e.g., during rebase); nothing to extract.
  exit 0
fi

# Match ticket keys like ENG-412 or OPS-9 anywhere in the branch name.
if [[ "$branch" =~ ([A-Z]{2,10}-[0-9]+) ]]; then
  ticket="${BASH_REMATCH[1]}"
  first_line="$(head -n 1 "$msg_file")"

  # Avoid duplicating the prefix if the user already wrote it via -m.
  if [[ "$first_line" != *"$ticket"* ]]; then
    tmp_file="$(mktemp)"
    trap 'rm -f "$tmp_file"' EXIT
    {
      printf '[%s] %s\n' "$ticket" "$first_line"
      tail -n +2 "$msg_file"
    } > "$tmp_file"
    mv "$tmp_file" "$msg_file"
  fi
fi
```

## Preserving Comments and Scissors

When `git commit` opens an interactive editor, `.git/COMMIT_EDITMSG` contains `#` comment lines (status summary, branch name) and, when `--verbose` is enabled, a `# ------------------------ >8 ------------------------` scissors line followed by the full diff.

Notice how the script above uses `head -n 1` and `tail -n +2`: it modifies only line 1 and copies every subsequent line verbatim. Never overwrite `$1` with a freshly generated file that drops `#` comments or the scissors marker, or `git commit --verbose` diffs will become part of the permanent commit message.

## `prepare-commit-msg` vs. `commit-msg`

- **`prepare-commit-msg`** runs *before* the user edits the message. It is **not** skipped by `git commit --no-verify`. Use it for helpful defaults and templates.
- **`commit-msg`** runs *after* the user saves the message. It **is** skipped by `--no-verify`. Use it to validate and reject malformed messages.

## Failure Modes

- **Breaking `git commit --amend` or `git rebase`**: Without checking `msg_source` (`merge|squash|commit`) and detached `HEAD`, the hook re-prepends `[ENG-412]` on every amend or interactive rebase `reword`, producing `[ENG-412] [ENG-412] ...`.
- **Printing to `stdout`**: Writing status messages to `stdout` instead of `stderr` clutters editor launches and scripted `git commit` wrappers.
- **Clobbering `merge` messages**: `git merge` passes `merge` as `$2` and pre-fills `.git/MERGE_MSG` with `Merge branch '...'`. Rewriting that line breaks standard merge commit conventions.
