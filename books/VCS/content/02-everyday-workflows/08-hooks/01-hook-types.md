---
title: Hook Types
---

# Hook Types: Pre-Commit, Commit-Msg, Pre-Push

Git defines over twenty hook points across commit creation, rebasing, patching, and network transport. In daily engineering workflows, three client-side hooks—`pre-commit`, `commit-msg`, and `pre-push`—handle nearly all local feedback, while `pre-receive` and `update` enforce policy on bare servers.

## Client-Side Hook Lifecycle

During `git commit`, Git fires hooks in a strict sequence before writing the commit object:

```text
git commit
  ├─► pre-commit           (no args; inspect staged index)
  ├─► prepare-commit-msg   (<msg-file> [<source> [<sha>]])
  ├─► [editor opens]
  ├─► commit-msg           (<msg-file>; validate final message)
  └─► post-commit          (no args; cannot abort)
```

During `git push`, Git resolves refs with the remote and then invokes:

```text
git push
  └─► pre-push             (<remote-name> <remote-url>; refs on stdin)
```

## `pre-commit`

`pre-commit` runs before the commit message editor opens. It receives **no command-line arguments** and **no stdin**. Its job is to inspect the **staged snapshot** (the index), not the working directory.

A frequent bug in hand-written `pre-commit` hooks is reading files directly from the working tree. If a developer has staged a clean version of `config.go` (`git add config.go`) and then added a temporary debug `fmt.Println` without staging it, reading `config.go` from disk tests the *unstaged* edit instead of what is actually being committed.

Inspect staged content with `git diff --cached` and `git show :<path>`:

```bash
#!/usr/bin/env bash
set -euo pipefail

# List staged files that were Added, Copied, or Modified (skip Deleted)
mapfile -d '' staged_files < <(
  git diff --cached --name-only -z --diff-filter=ACM
)

if ((${#staged_files[@]} == 0)); then
  exit 0
fi

for file in "${staged_files[@]}"; do
  # Read the exact staged blob from the index, not the working tree
  if git show ":$file" | grep -qE 'BEGIN (RSA|OPENSSH|EC) PRIVATE KEY'; then
    echo "error: private key detected in staged file: $file" >&2
    exit 1
  fi
done
```

> [!TIP]
> Always use `-z` with `git diff --cached --name-only` and `mapfile -d ''` (or `xargs -0`) so filenames containing spaces or special characters do not break the hook.

## `commit-msg`

`commit-msg` runs after the user saves and closes the commit message editor. Git passes **one argument**: the path to the temporary file containing the commit message (for example `.git/COMMIT_EDITMSG`).

If the hook exits non-zero, Git aborts the commit and leaves the drafted message in `.git/COMMIT_EDITMSG` so the user does not lose their text. If the hook modifies the file in place (for example, normalizing whitespace or appending a trailer), Git uses the updated message.

Example `commit-msg` hook enforcing Conventional Commits while allowing `Merge` and `Revert` commits:

```bash
#!/usr/bin/env bash
set -euo pipefail

msg_file="$1"
subject=$(head -n 1 "$msg_file")

if [[ "$subject" =~ ^(Merge|Revert)\  ]]; then
  exit 0
fi

pattern='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore)(\([a-z0-9._-]+\))?!?: .{1,72}$'
if [[ ! "$subject" =~ $pattern ]]; then
  echo "error: commit subject must follow Conventional Commits (<= 72 chars):" >&2
  echo "  <type>(<optional-scope>): <description>" >&2
  echo "got: $subject" >&2
  exit 1
fi
```

## `pre-push`

`pre-push` runs during `git push` after Git connects to the remote and learns which refs exist there, but **before** any packfiles are uploaded.

- **Arguments**: `$1` is the remote name (such as `origin`), and `$2` is the remote URL.
- **Standard input**: One line per ref being pushed, formatted as:
  `<local-ref> <local-oid> <remote-ref> <remote-oid>`

When deleting a remote branch (`git push origin --delete old-branch`), `<local-ref>` is `(delete)` and `<local-oid>` is all zeros (`0000000000000000000000000000000000000000` for SHA-1, or 64 zeros for SHA-256).

Example `pre-push` hook that blocks direct pushes to `main` and prevents deleting release tags:

```bash
#!/usr/bin/env bash
set -euo pipefail

remote_name="$1"
zero_oid_re='^0+$'

while read -r local_ref local_oid remote_ref remote_oid; do
  if [[ "$remote_ref" == "refs/heads/main" ]]; then
    echo "error: direct push to $remote_name/main is blocked; open a PR instead." >&2
    exit 1
  fi

  if [[ "$local_oid" =~ $zero_oid_re && "$remote_ref" == refs/tags/v* ]]; then
    echo "error: deleting release tag $remote_ref on $remote_name is blocked." >&2
    exit 1
  fi
done
```

> [!WARNING]
> If a `pre-push` hook does not read `stdin`, it may still succeed on small pushes, but it will miss ref deletions and multi-ref pushes (`git push --all`). Always loop over `stdin` line by line.

## Server-Side Counterparts

On bare Git servers, three hooks mirror the push lifecycle:

| Server Hook | Scope | Typical Role |
| :--- | :--- | :--- |
| `pre-receive` | Once per push, receives all `<old-oid> <new-oid> <ref>` lines on `stdin` | Atomic policy check across all pushed refs |
| `update` | Once per updated ref (`$1=ref`, `$2=old-oid`, `$3=new-oid`) | Per-branch ACLs (accept `feature/*`, reject `main`) |
| `post-receive` | After refs are updated | Triggering webhooks, CI builds, or notifications |

## Failure Modes

### Running `git commit --amend` or `git rebase` Triggers Commit Hooks

`git commit --amend` fires `pre-commit` and `commit-msg`. Interactive `git rebase` fires `commit-msg` when rewording or squashing, and `pre-commit` if you stop to edit a commit. Keep hooks idempotent so re-running them on amended commits does not duplicate trailers or fail on already-formatted text.

### Unhandled Empty `stdin` on `pre-push`

If everything is already up to date, `git push` may invoke `pre-push` with empty `stdin`. A `while read` loop naturally exits `0` in that case, whereas scripts assuming at least one line fail unexpectedly.
