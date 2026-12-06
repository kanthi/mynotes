---
title: Git argument injection and `--` / `--end-of-options`
---

# Git argument injection and `--` / `--end-of-options`

Any server, CI script, webhook handler, or CLI wrapper that passes an untrusted branch name, tag, remote URL, or file path into a `git` command is vulnerable to **argument injection** if that string begins with `-` or `--`. Even without a shell (`shell=False`), Git's own CLI parser interprets strings starting with `-` as flags—allowing attackers to execute arbitrary commands via `--upload-pack=...`, overwrite files via `--output=...`, or alter repository behavior via `-c ...`.

## How Git Argument Injection Works

Consider a backend service or CI script that inspects a user-supplied branch name or clones a user-supplied repository URL:

```bash
# VULNERABLE: $BRANCH and $REPO_URL are untrusted user inputs
git ls-remote "$REPO_URL" "$BRANCH"
git log "$BRANCH"
```

If an attacker supplies `REPO_URL="--upload-pack=touch /tmp/pwned; false"` or `BRANCH="--output=/tmp/overwrite.txt"` (for commands like `git log --output=...` or `git diff --output=...`), Git parses the string as an option rather than a URL or branch name:

```text
$ git ls-remote "--upload-pack=id >&2" https://example.com/repo.git
uid=1000(runner) gid=1000(runner) groups=1000(runner)
fatal: Could not read from remote repository.
```

Because `git` itself executes `--upload-pack` (or `--receive-pack`, `--exec`, `-c core.fsmonitor=...`), avoiding `bash -c` or `shell=True` does **not** prevent remote code execution.

## `--` vs. `--end-of-options`: The Critical Distinction

Many developers place `--` before every variable in a Git command, assuming `--` stops all option parsing. **That assumption is false for branch names, tags, and commit SHAs.**

In Git's CLI grammar, arguments fall into three positional zones:

```text
git <subcommand> [options] [--end-of-options] [revisions/refs...] [--] [pathspecs...]
```

- **`--` separates revisions from pathspecs (file paths).** Anything *after* `--` is treated strictly as a file path, never as a branch or commit. Anything *before* `--` is still parsed as an option if it starts with `-`.
- **`--end-of-options` (introduced in Git 2.24) terminates option parsing while still allowing revisions and refs.** Anything between `--end-of-options` and `--` is parsed strictly as a revision/ref, even if it starts with `-` (such as a branch literally named `--upload-pack=evil` or `-n`).

Compare the behavior on `git log`:

```bash
# 1. WRONG: $REF is before `--`, so `--output=/tmp/pwn` is parsed as a CLI flag!
git log "$REF" -- "$FILE_PATH"

# 2. WRONG: $REF is after `--`, so Git treats it as a file path, breaking branch lookups!
git log -- "$REF"

# 3. RIGHT: `--end-of-options` stops flag parsing; $REF is a revision, $FILE_PATH is a pathspec.
git log --end-of-options "$REF" -- "$FILE_PATH"
```

> [!IMPORTANT]
> Not all Git subcommands accept `--end-of-options` uniformly, and commands that take **remote URLs** (`git clone`, `git fetch`, `git ls-remote`) still require explicit input validation against leading hyphens and dangerous protocols.

## Subcommands Without Full `--end-of-options` Protection

Test your exact Git version and subcommand behavior rather than assuming `--end-of-options` works everywhere:

| Subcommand | `--end-of-options` Support | Safe Handling Pattern |
| :--- | :--- | :--- |
| `git log`, `git show`, `git diff`, `git rev-list` | Supported (Git 2.24+) | `git <cmd> --end-of-options "$REF" -- "$PATH"` |
| `git rev-parse --verify` | Supported (Git 2.24+) | `git rev-parse --verify --end-of-options "$REF^{commit}"` |
| `git archive` | Supported, but `--output` / `--exec` are dangerous | Reject leading `-` on all inputs; use `--end-of-options` |
| `git clone`, `git fetch`, `git ls-remote` | Partial / varies on URL positional arg | Reject leading `-` on URLs and refs; restrict `GIT_ALLOW_PROTOCOL` |
| `git branch`, `git tag`, `git checkout` | Supported in modern Git, but ref rules forbid leading `-` in many forms | Validate ref names with `git check-ref-format` |

## Defense-in-Depth Wrapper Patterns

Never rely on a single quoting trick when wrapping Git in automation. Combine four layers:

1. **Reject leading hyphens explicitly** on any argument that is not supposed to be a flag.
2. **Validate ref names and resolve to a raw object ID (OID)** using `git rev-parse --verify --end-of-options` before passing to downstream commands. A 40-character (SHA-1) or 64-character (SHA-256) hex OID can never start with `-`.
3. **Restrict remote transport protocols** by setting `GIT_ALLOW_PROTOCOL=https:ssh` in the environment. This blocks `ext::sh -c ...`, `fd::`, `file://`, and custom remote helpers that execute local commands.
4. **Always use `--end-of-options` and `--`** in the exact positional order.

### Safe Bash Wrapper

```bash
#!/usr/bin/env bash
set -euo pipefail

safe_git_show_file() {
  local user_ref="$1"
  local user_path="$2"

  # 1. Reject empty inputs or leading hyphens
  if [[ -z "$user_ref" || "$user_ref" == -* ]]; then
    echo "ERROR: Invalid ref name" >&2
    return 1
  fi
  if [[ -z "$user_path" || "$user_path" == -* ]]; then
    echo "ERROR: Invalid file path" >&2
    return 1
  fi

  # 2. Validate ref syntax if it is a branch/tag name, and resolve to an immutable commit OID
  local commit_oid
  commit_oid=$(git rev-parse --verify --quiet --end-of-options "${user_ref}^{commit}") || {
    echo "ERROR: Unknown or invalid commit reference" >&2
    return 1
  }

  # 3. Pass resolved hex OID and pathspec safely
  git show --end-of-options "${commit_oid}:${user_path}" --
}
```

### Safe Python Wrapper

In Python, Go, or Rust, always invoke `git` with an argument array (`shell=False`), lock down `GIT_ALLOW_PROTOCOL`, and enforce `--end-of-options` + `--`:

```python
import os
import re
import subprocess

HEX_OID_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
ALLOWED_REMOTE_RE = re.compile(r"^https://[a-zA-Z0-9._-]+/[a-zA-Z0-9._/-]+\.git$")


def safe_ls_remote(repo_url: str, branch: str) -> str:
    if not ALLOWED_REMOTE_RE.match(repo_url):
        raise ValueError("Rejected repository URL")
    if not branch or branch.startswith("-"):
        raise ValueError("Rejected branch name")

    # Validate branch syntax with git check-ref-format
    subprocess.run(
        ["git", "check-ref-format", "--allow-onelevel", branch],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    env = os.environ.copy()
    env["GIT_ALLOW_PROTOCOL"] = "https"
    env["GIT_TERMINAL_PROMPT"] = "0"

    proc = subprocess.run(
        ["git", "ls-remote", "--heads", "--", repo_url, f"refs/heads/{branch}"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout
```

> [!WARNING]
> Notice `GIT_TERMINAL_PROMPT=0` and `GIT_ALLOW_PROTOCOL=https` in the Python example. Without `GIT_ALLOW_PROTOCOL`, a URL like `ext::sh -c id% >&2` executes arbitrary shell commands even when `repo_url` does not start with `-`. Without `GIT_TERMINAL_PROMPT=0`, a private or nonexistent URL can hang a background service waiting for interactive credentials.

## Related Git Parsing Hazards

Argument injection is often paired with repository configuration attacks when cloning or inspecting untrusted repositories on a server. For example, passing `-c` flags or operating on repositories with forged `.git/config` files can trigger `core.fsmonitor` or `core.sshCommand` execution—covered in [Missing `.git`, forged config, and `core.fsmonitor`](08-missing-dotgit-forged-config-fsmonitor.md).

## Failure Modes and Pitfalls

- **Using `--` without `--end-of-options` on revision commands**: `git diff "$BASE" "$HEAD" -- "$PATH"` still executes flags if `$BASE` or `$HEAD` starts with `-` (e.g., `--output=/etc/cron.d/pwn` or `-S...`).
- **Validating only `branch` but not `repo_url`**: In `git clone "$URL" "$DIR"`, a URL starting with `--upload-pack=...` or `-c ...` is parsed as an option before `$DIR` is ever read.
- **Allowing `ext::` or `file://` protocols**: Even when leading hyphens are blocked, an attacker-controlled remote URL using `ext::` executes local commands, and `file://` can leak local bare repositories on multi-tenant servers.
- **Passing unvalidated `$REF` into `git rev-parse` with `^{}` syntax**: If `$REF` is `HEAD^{/!command}`, `rev-parse` evaluates regexes against commit messages. Always reject leading `-`, constrain ref characters where possible, and avoid passing arbitrary rev-parse expressions from untrusted users.
