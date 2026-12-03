---
title: 'Hands-On: A Pre-Commit Hook'
---

# Hands-On: Create a Pre-Commit Hook

A reliable `pre-commit` hook has one strict invariant: **it must inspect only what is staged in the index, never the working tree**. If a file has both staged and unstaged changes, checking the file on disk mixes unstaged work into the commit decision.

## Step 1: Set Up a Scratch Repository

Create an isolated repository in `/tmp` so you can test both failing and passing commits safely:

```bash
mkdir -p /tmp/hook-lab && cd /tmp/hook-lab
git init -b main
git config user.name "Lab User"
git config user.email "lab@example.com"
```

## Step 2: Write an Index-Safe `pre-commit` Hook

This hook performs three fast checks on staged content only:

1. Runs `git diff --cached --check` to catch trailing whitespace and unresolved conflict markers.
2. Iterates over staged Added, Copied, or Modified (`--diff-filter=ACM`) files using null-delimited output (`-z`) so filenames with spaces or special characters do not break.
3. Reads each staged blob directly from the index via `git show ":$path"` to scan for accidental private key headers or `TODO(nocommit)` markers.

```bash
cat <<'EOF' > .git/hooks/pre-commit
#!/usr/bin/env bash
set -euo pipefail

# 1. Built-in whitespace and conflict-marker check against the staged index.
if ! git diff --cached --check; then
  printf 'pre-commit: whitespace or conflict marker error in staged changes.\n' >&2
  exit 1
fi

# 2. Inspect staged file contents (never the working tree on disk).
blocked=0
while IFS= read -r -d '' path; do
  # Skip binary files by checking if git diff treats them as binary, or inspect text safely.
  if git show ":$path" | grep -qE 'BEGIN (RSA|OPENSSH|EC|PGP) PRIVATE KEY|TODO\(nocommit\)'; then
    printf 'pre-commit: blocked marker or private key header in staged file: %s\n' "$path" >&2
    blocked=1
  fi
done < <(git diff --cached --name-only --diff-filter=ACM -z)

if (( blocked )); then
  exit 1
fi
EOF
chmod 0755 .git/hooks/pre-commit
```

> [!NOTE]
> `git diff --cached` works even on an empty repository before the first commit exists. Modern Git automatically compares the index against the empty tree (`4b825dc642cb6eb9a060e54bf8d69288fbee4904`) when `HEAD` is unborn.

## Step 3: Verify Rejection on Staged Content

Stage a file containing `TODO(nocommit)` and attempt a commit:

```bash
printf 'config = true\n# TODO(nocommit) remove debug key\n' > app.conf
git add app.conf
git commit -m "Add initial config"
```

```text
pre-commit: blocked marker or private key header in staged file: app.conf
```

Check `git status`: the commit was aborted, `HEAD` was not created, and `app.conf` remains safely staged in the index.

## Step 4: Verify Index Isolation Against Unstaged Edits

Now test the crucial edge case. Fix `app.conf`, stage the clean version, and then add a `TODO(nocommit)` line *only in the working tree* without staging it:

```bash
printf 'config = true\n' > app.conf
git add app.conf
printf '# TODO(nocommit) local scratch note\n' >> app.conf

git commit -m "Add clean config"
```

```text
[main (root-commit) ...] Add clean config
 1 file changed, 1 insertion(+)
```

The commit succeeds because `git show ":app.conf"` read the clean blob from the index and ignored the unstaged line on disk. A naive hook that ran `grep` on `app.conf` directly would have falsely rejected the commit.

## Step 5: Test Directly with `git hook run`

You can re-run the hook at any time without committing:

```bash
git add app.conf
git hook run pre-commit
```

Because the unstaged `TODO(nocommit)` is now staged, `git hook run pre-commit` exits `1` and prints the diagnostic message to `stderr`.

## Failure Modes to Watch For

- **Passing filenames without `-z`**: Using `for f in $(git diff --cached --name-only)` breaks on filenames containing spaces, tabs, or newlines. Always pair `-z` with `while IFS= read -r -d ''`.
- **Deleted files in the loop**: Without `--diff-filter=ACM`, `git diff --cached --name-only` includes deleted files (`D`). Calling `git show ":$path"` on a deleted file fails because the path is no longer in the index.
- **Large binary blobs in `grep`**: If a developer stages a 50 MiB binary asset, piping `git show ":$path"` into `grep` wastes CPU. In repositories with large binaries, filter by extension or check `git diff --cached --numstat` (which prints `-` for binary line counts) before scanning.
