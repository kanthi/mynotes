---
title: Writing a Hook
---

# Writing Your First Hook

A Git hook is any executable file placed in `.git/hooks/` (or a configured hook directory) whose filename matches one of Git's lifecycle events. When that event fires, Git spawns the file via `execve`, passes event-specific arguments and standard input, and inspects the exit code: `0` allows the Git command to proceed, and any non-zero exit code aborts the operation for pre-action hooks.

## Execution Contract

Before writing a line of shell or Python, understand the exact environment Git sets up when it invokes a client-side hook:

| Property | Behavior | Why it matters |
|----------|----------|----------------|
| **Filename** | Must match the event name exactly (e.g., `pre-commit`, not `pre-commit.sh`) | Files ending in `.sample` or `.sh` are ignored |
| **Permissions** | Must have the executable bit set (`chmod +x` / `0755`) | Non-executable files are silently skipped by Git |
| **Shebang** | First line must name an interpreter (`#!/usr/bin/env bash`) | Without a valid shebang, `execve` fails with `ENOEXEC` |
| **Working directory** | Root of the working tree for normal/worktree checkouts; `$GIT_DIR` for bare repos | Relative paths in scripts resolve from the repo root, not `.git/hooks/` |
| **Streams** | `stdout` and `stderr` go to the terminal; some hooks read `stdin` | Hooks that read `stdin` (like `pre-push`) lose data if a subcommand drains `stdin` |

Git also exports several environment variables into the hook process, including `GIT_DIR`, `GIT_INDEX_FILE` (crucial during partial commits like `git commit -p` or `git commit <file>`), and `GIT_EXEC_PATH`.

> [!IMPORTANT]
> Never assume `GIT_INDEX_FILE` is `.git/index`. When you run `git commit path/to/file`, Git creates a temporary index file and points `GIT_INDEX_FILE` to it. Standard `git diff --cached` and `git show :file` honor `GIT_INDEX_FILE` automatically; custom scripts that hardcode `.git/index` break partial commits.

## Creating and Installing a Hook

Use `install -m 0755` or `chmod +x` so permissions are set explicitly. Starting every Bash hook with `set -euo pipefail` ensures that typos, unset variables, or failing pipeline commands abort cleanly instead of silently exiting `0`.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Print diagnostics to stderr so stdout stays clean for Git and pipelines.
printf 'commit-msg: checking %s\n' "$1" >&2

msg_file="$1"
first_line="$(head -n 1 "$msg_file")"

if [[ "$first_line" == WIP* ]] || [[ "$first_line" == wip* ]]; then
  printf 'error: commit subject starts with WIP; squash or reword before committing.\n' >&2
  exit 1
fi
```

Install it into the local repository:

```bash
cat <<'EOF' > .git/hooks/commit-msg
#!/usr/bin/env bash
set -euo pipefail

msg_file="$1"
first_line="$(head -n 1 "$msg_file")"

if [[ "$first_line" == WIP* ]] || [[ "$first_line" == wip* ]]; then
  printf 'error: commit subject starts with WIP; squash or reword before committing.\n' >&2
  exit 1
fi
EOF
chmod 0755 .git/hooks/commit-msg
```

## Testing Hooks Without Triggering Full Workflows

Modern Git includes `git hook run`, which executes a hook directly in the exact environment Git uses, without creating dummy commits or pushing to remotes:

```bash
# Create a temporary message file and test commit-msg directly
printf 'WIP: broken test\n' > /tmp/test-msg.txt
git hook run commit-msg -- /tmp/test-msg.txt
```

```text
error: commit subject starts with WIP; squash or reword before committing.
```

If a hook does not exist, `git hook run` exits non-zero unless you pass `--ignore-missing`.

## Common Failure Modes

### Missing Executable Bit or CRLF Line Endings

If a hook is created on Windows or edited with `\r\n` line endings, Linux `execve` sees `#!/usr/bin/env bash\r` and fails with `cannot execute: required file not found` because there is no interpreter named `bash\r`. Strip carriage returns with `sed -i 's/\r$//' .git/hooks/commit-msg` or configure `.gitattributes` with `*.sh text eol=lf` for shared hook scripts.

### Unintended `stdin` Consumption

Hooks such as `pre-push` and `post-rewrite` receive data on `stdin`. If your script invokes an interactive tool or a command that reads `stdin` before your parser runs, the input stream is emptied. Read `stdin` into a variable or array once at the top of the script.

### Inspecting the Working Tree Instead of the Index

Running a linter directly against `src/app.py` on disk during `pre-commit` checks unstaged edits rather than what is actually being committed. If a developer runs `git add -p` and leaves debug prints unstaged, a working-tree linter falsely blocks the commit—or worse, passes when the staged version is broken. See [Hands-On: Create a Pre-Commit Hook](04-hands-on-pre-commit.md) for the index-safe pattern.

### Unhandled `SIGPIPE` Under `set -o pipefail`

When a hook pipes `git rev-list` or `git diff` into `head -n 1` or `grep -q`, the downstream reader closes the pipe early. Under `set -o pipefail`, the upstream Git process receives `SIGPIPE` (exit code `141`) and fails the pipeline. Either consume the full stream in `awk`/`while read`, or guard the pipeline explicitly when early exit is intentional.
