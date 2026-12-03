---
title: A pre-push guard against large files and runaway LFS uploads
---

# A pre-push guard against large files and runaway LFS uploads

Mistakes committed locally can be rewritten with `git reset` or `git filter-repo` before anyone else sees them. On `git push`, that changes—especially when Git LFS is installed. Once `git lfs pre-push` uploads large binaries to GitHub (or another LFS server), those LFS objects remain stored against your account quota even if you force-push a rewritten Git history; removing them requires contacting support or deleting the repository. A `pre-push` guard closes this reversibility gap by sizing both raw Git blobs and pending LFS pointer uploads *before* handing control to `git lfs pre-push`.

![Pre-push large-file and LFS budget guard showing local object sizing before handing off stdin to git lfs pre-push](../../../images/diagram-vcs-pre-push-large-file-guard.svg)

## The `pre-push` Stdin and Argument Contract

When you run `git push <remote>`, Git invokes `pre-push` with two positional arguments and one line per ref update on `stdin`:

- `$1`: Remote name (e.g., `origin`) or URL if pushing directly to a URL.
- `$2`: Remote URL (e.g., `git@github.com:org/repo.git`).
- `stdin`: Lines of the form `<local_ref> <local_oid> <remote_ref> <remote_oid>`.

Two special OID values appear on `stdin`:

1. **Branch deletion**: `<local_oid>` is all zeros (`0000...`, 40 chars for SHA-1 or 64 chars for SHA-256). There are no new objects to push.
2. **New branch**: `<remote_oid>` is all zeros. You must compare `<local_oid>` against existing remote-tracking refs (`--not --remotes`) rather than `<remote_oid>..<local_oid>`.

> [!CAUTION]
> Reading `stdin` inside your guard drains the pipe. If you then run `git lfs pre-push "$@"`, it receives empty `stdin` and **silently uploads zero LFS objects**, leaving broken LFS pointers on the remote. Always buffer `stdin` into a variable first and replay it into `git lfs pre-push`.

## Building the `pre-push` Guard

The script below enforces two independent local budgets before delegating to `git lfs pre-push`:

- **`MAX_BYTES`** (default 5 MiB): Rejects any raw Git blob in the push range that exceeds the threshold, catching un-LFS'd binaries before they bloat the Git pack.
- **`LFS_BUDGET`** (default 100 MiB): Parses new Git LFS pointer files (`version https://git-lfs.github.com/spec/v1` and `size <bytes>`) in the push range and aborts if the total LFS upload exceeds the budget.

```bash
#!/usr/bin/env bash
set -euo pipefail

remote_name="${1:-}"
remote_url="${2:-}"

MAX_BYTES="${MAX_BYTES:-5242880}"       # 5 MiB per raw Git blob
LFS_BUDGET="${LFS_BUDGET:-104857600}"   # 100 MiB total LFS upload per push

# Buffer stdin so we can inspect ref updates AND forward them to git lfs pre-push.
stdin_data="$(cat)"

if [[ -z "$stdin_data" ]]; then
  exit 0
fi

# Collect commit ranges for all non-delete ref updates.
declare -a rev_args=()
while IFS=' ' read -r local_ref local_oid remote_ref remote_oid; do
  [[ -z "${local_oid:-}" ]] && continue

  # Skip branch/tag deletions (local_oid is all zeros).
  if [[ "$local_oid" =~ ^0+$ ]]; then
    continue
  fi

  if [[ "$remote_oid" =~ ^0+$ ]]; then
    # New remote ref: exclude objects already reachable on any remote-tracking ref.
    rev_args+=("$local_oid" "--not" "--remotes")
  else
    rev_args+=("${remote_oid}..${local_oid}")
  fi
done <<< "$stdin_data"

if (( ${#rev_args[@]} > 0 )); then
  lfs_total=0
  oversize=0

  # Inspect every new object in the push range once.
  while IFS=' ' read -r oid obj_type obj_size obj_path; do
    [[ "$obj_type" == "blob" ]] || continue

    if (( obj_size > MAX_BYTES )); then
      printf 'pre-push: raw blob exceeds MAX_BYTES (%d > %d): %s (%s)\n' \
        "$obj_size" "$MAX_BYTES" "${obj_path:-<unknown>}" "${oid:0:7}" >&2
      oversize=1
    fi

    # LFS pointers are small text blobs (< 1 KiB) starting with the LFS spec header.
    if (( obj_size > 0 && obj_size < 1024 )); then
      pointer_header="$(git cat-file blob "$oid" 2>/dev/null | head -n 3 || true)"
      if [[ "$pointer_header" == *"version https://git-lfs.github.com/spec/v1"* ]]; then
        lfs_bytes="$(printf '%s\n' "$pointer_header" | awk '/^size / { print $2 }')"
        if [[ "$lfs_bytes" =~ ^[0-9]+$ ]]; then
          lfs_total=$(( lfs_total + lfs_bytes ))
        fi
      fi
    fi
  done < <(
    git rev-list --objects "${rev_args[@]}" \
      | git cat-file --batch-check='%(objectname) %(objecttype) %(objectsize) %(rest)'
  )

  if (( oversize )); then
    printf 'pre-push: aborted before upload. Track large files with Git LFS or remove them from history.\n' >&2
    exit 1
  fi

  if (( lfs_total > LFS_BUDGET )); then
    printf 'pre-push: LFS upload (%d bytes) exceeds LFS_BUDGET (%d bytes). Push aborted (0 bytes uploaded).\n' \
      "$lfs_total" "$LFS_BUDGET" >&2
    exit 1
  fi
fi

# Both local checks passed; hand off original stdin to git-lfs if installed.
if command -v git-lfs >/dev/null 2>&1; then
  printf '%s\n' "$stdin_data" | exec git lfs pre-push "$remote_name" "$remote_url"
fi
```

Install the script as `.git/hooks/pre-push` (or register it via [config-based hooks](08-config-based-hooks.md)):

```bash
chmod 0755 .git/hooks/pre-push
```

> [!TIP]
> You can temporarily raise the limit for an intentional large release asset without editing the hook:
> `LFS_BUDGET=$((500 * 1024 * 1024)) git push origin main`

## Failure Modes

- **Forgetting to pass `stdin` to `git lfs pre-push`**: Consuming `stdin` with `while read` directly and then calling `git lfs pre-push` leaves LFS uploads unexecuted, causing `git push` to push dangling LFS pointer files that fail checkout for teammates.
- **Hardcoding 40-zero SHA-1 checks**: Repositories initialized with `--object-format=sha256` use 64-character zero OIDs. Matching `^0+$` handles both SHA-1 and SHA-256 safely.
- **Assuming `pre-push` protects shared repos alone**: `git push --no-verify` skips `pre-push` entirely. Pair this client guard with server-side `pre-receive` size limits or repository rulesets on your forge.
