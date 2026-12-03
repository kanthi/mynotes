---
title: post-checkout and post-merge
---

# post-checkout and post-merge

`post-checkout` and `post-merge` are **informational** hooks: they run after `HEAD` and the working tree have already updated, so their exit status cannot abort the Git command. Teams use them to keep local developer environments synchronized—warning when lockfiles change, pruning stale bytecode or build artifacts, or reminding developers to run migrations.

## `post-checkout` Invocation Contract

Git invokes `post-checkout` after `git checkout`, `git switch`, `git restore --source=...`, and `git clone` (unless `--no-checkout` is passed):

| Argument | Meaning | Typical values |
|----------|---------|----------------|
| `$1` | Previous `HEAD` commit OID | 40-char SHA-1 (or 64-char SHA-256); all zeros (`0000...`) on `git clone` |
| `$2` | New `HEAD` commit OID | Target commit OID |
| `$3` | Checkout mode flag | `1` for branch/commit checkout; `0` for file-only checkout (`git checkout -- file`) |

> [!IMPORTANT]
> Always check `[[ "$3" == "1" ]]` at the top of `post-checkout`. Without that guard, restoring a single file (`git checkout -- README.md`) triggers the entire hook.

### Detecting Lockfile Changes on Branch Switch

Running `npm ci` or `uv sync` automatically on every branch switch slows down `git switch` and can fail offline. A safer pattern prints a loud, actionable notice only when a lockfile actually changed between `$1` and `$2`:

```bash
#!/usr/bin/env bash
set -euo pipefail

prev_head="$1"
new_head="$2"
is_branch_checkout="$3"

# Ignore single-file checkouts.
if [[ "$is_branch_checkout" != "1" ]]; then
  exit 0
fi

# On initial clone, prev_head is all zeros; skip diffing against a nonexistent commit.
if [[ "$prev_head" =~ ^0+$ ]] || [[ "$prev_head" == "$new_head" ]]; then
  exit 0
fi

if git diff --name-only "$prev_head" "$new_head" -- | grep -qE '^(package-lock\.json|pnpm-lock\.yaml|uv\.lock|Cargo\.lock|go\.sum)$'; then
  printf '\n[post-checkout] Dependency lockfile changed between %s and %s.\n' \
    "${prev_head:0:7}" "${new_head:0:7}" >&2
  printf '[post-checkout] Run your package manager sync before running tests.\n\n' >&2
fi
```

## `post-merge` Invocation Contract

Git runs `post-merge` after a successful `git merge` or `git pull` (when `pull` performs a merge rather than a rebase). It receives a single argument:

| Argument | Meaning | Values |
|----------|---------|--------|
| `$1` | Squash flag | `1` if `git merge --squash` was used; `0` for a normal or fast-forward merge |

Inside `post-merge`, Git sets `ORIG_HEAD` to the commit `HEAD` pointed to before the merge. Comparing `ORIG_HEAD` to `HEAD` reveals every file brought in by the merge:

```bash
#!/usr/bin/env bash
set -euo pipefail

is_squash="$1"

# Skip if ORIG_HEAD is unavailable (rare edge case).
if ! git rev-parse --verify --quiet ORIG_HEAD >/dev/null; then
  exit 0
fi

changed="$(git diff --name-only ORIG_HEAD HEAD -- || true)"
if printf '%s\n' "$changed" | grep -qE '^(package-lock\.json|uv\.lock|go\.sum)$'; then
  printf '[post-merge] Lockfiles updated (squash=%s); refresh dependencies.\n' "$is_squash" >&2
fi
```

## What About `git pull --rebase`?

`post-merge` does **not** run after `git pull --rebase` or `git rebase`, because rebase rewrites commits rather than creating a merge. If your workflow relies on rebasing, add a `post-rewrite` hook (which receives `rebase` or `amend` as `$1` and `<old-oid> <new-oid>` pairs on `stdin`) or share a single helper script called by both `post-checkout` and `post-merge`.

## Failure Modes

- **Blocking `git switch` with slow installs**: Running `npm install` synchronously in `post-checkout` freezes branch switching for tens of seconds, breaks offline work, and fails when switching to an older commit just to inspect a file. Emit a warning or run a fast, idempotent check instead.
- **Crashing on `git clone`**: Passing `0000000000000000000000000000000000000000` to `git diff` causes `fatal: bad object`. Always match `^0+$` to handle both SHA-1 (40 zeros) and SHA-256 (64 zeros) repositories.
- **Recursive hook invocation**: Calling `git checkout` or `git switch` inside `post-checkout` triggers `post-checkout` again. Never mutate `HEAD` from inside `post-*` hooks.
