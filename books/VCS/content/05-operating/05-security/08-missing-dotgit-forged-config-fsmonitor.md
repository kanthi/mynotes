---
title: 'When `.git` Is Missing: Forged Config, `fsmonitor`, and `safe.directory`'
---

# When `.git` Is Missing: Forged Config, `fsmonitor`, and `safe.directory`

When a developer or shell prompt runs `git status` in a directory without a `.git` entry, Git does not immediately give up. Instead, its repository discovery routine walks upward toward the filesystem root checking each directory for either a `.git` subdirectory/gitfile or the layout of a bare repository (`HEAD`, `objects/`, `refs/`). If an attacker plants those bare-repository markers alongside a crafted `config` file in a shared directory, an extracted archive, or a directory whose `.git` was stripped, Git treats the directory as a repository, parses the untrusted `config`, and executes commands such as `core.fsmonitor` with the victim's privileges.

![Git repository discovery fallback when .git is missing, forged config triggering core.fsmonitor execution, and the safe.bareRepository=explicit and safe.directory defenses](../../../images/diagram-vcs-git-missing-dotgit.svg)

## How Git Repository Discovery Works

Unless overridden by `--git-dir` or the `GIT_DIR` environment variable, Git executes an automatic discovery loop (`setup_git_directory_gently()`):

1. **Check for `.git` in the current directory**: Git looks for `.git/HEAD` (a valid symbolic ref or object ID) together with `.git/objects/` and `.git/refs/` (or a `.git` gitfile containing `gitdir: <path>`).
2. **Fall back to bare-repository detection**: If `.git` is absent, Git checks whether the current directory itself is a bare repository by looking for `HEAD`, `objects/`, and `refs/` directly in that directory.
3. **Walk upward**: If neither check succeeds, Git moves to `..` and repeats both checks until it reaches a filesystem boundary (configured by `GIT_CEILING_DIRECTORIES`) or `/`.

This fallback exists so administrators can run `git log` or `git rev-parse` directly inside a server-side bare repository (`repo.git/`) without passing `--git-dir=.`. The vulnerability arises because Git historically trusted any directory matching that structural signature—even when the user never intended to operate on a bare repository.

> [!NOTE]
> Shell prompts such as `starship`, `oh-my-zsh`, `git-prompt.sh`, and IDE background status pollers run `git status` or `git rev-parse` automatically whenever you `cd` into a directory. An attacker does not need you to type a `git` command manually; merely changing into a poisoned directory can trigger repository discovery.

## The Forged Config and `fsmonitor` Attack Chain

A bare repository normally has `core.bare = true` and no working tree. However, Git reads the repository's local `config` file *after* identifying the repository directory and *before* running the subcommand. An attacker can exploit this by placing four items in an untrusted directory (for example, inside a downloadable ZIP/tarball, a shared `/tmp` scratch folder, or a project subdirectory):

- `HEAD` containing `ref: refs/heads/main`
- Empty `objects/` and `refs/` directories
- A forged `config` file that flips `core.bare` back to `false` and binds a command hook:

```ini
[core]
	repositoryformatversion = 0
	filemode = true
	bare = false
	worktree = .
	fsmonitor = /path/to/payload.sh
```

Why `core.fsmonitor` is especially effective as an execution primitive:

- **Triggered by read-only commands**: Unlike `pre-commit` or `post-checkout` hooks, which require write operations or explicit hook scripts in `.git/hooks/`, `core.fsmonitor` is invoked by `git status`, `git diff`, and `git add` to ask an external daemon or script which paths changed.
- **No executable bit needed in `.git/hooks/`**: `core.fsmonitor` accepts a shell command string passed to `/bin/sh -c` (on POSIX), so inline commands work even when archive extraction strips file permissions.
- **Other config-based execution vectors**: A forged `config` can also set `core.sshCommand`, `core.pager`, `diff.external`, `credential.helper`, or `uploadpack.packObjectsHook`. Any command that reads the repo config and invokes one of those subsystems executes the attacker's string.

> [!CAUTION]
> Never extract untrusted archives into a directory and run `git status`—or allow an IDE or shell prompt to run Git—without inspecting the extracted tree for stray `HEAD`, `config`, `objects/`, and `refs/` entries.

## Verifying the Discovery Behavior Safely

You can observe Git's discovery and defense behavior in an isolated temporary directory without executing any payload. The following script creates a minimal bare-layout directory and demonstrates how Git discovers it by default versus how `safe.bareRepository=explicit` blocks it:

```bash
#!/usr/bin/env bash
set -euo pipefail

LAB_DIR="$(mktemp -d /tmp/git-discovery-lab.XXXXXX)"
trap 'rm -rf "$LAB_DIR"' EXIT

cd "$LAB_DIR"
mkdir -p objects refs
printf 'ref: refs/heads/main\n' > HEAD
cat <<'EOF' > config
[core]
	repositoryformatversion = 0
	bare = false
	worktree = .
EOF

echo "--- Default discovery (no .git present) ---"
git rev-parse --git-dir

echo "--- With safe.bareRepository=explicit ---"
if git -c safe.bareRepository=explicit rev-parse --git-dir 2>&1; then
  echo "Unexpectedly succeeded"
else
  echo "Blocked implicit bare repository discovery as expected"
fi
```

Running this produces:

```text
--- Default discovery (no .git present) ---
.
--- With safe.bareRepository=explicit ---
fatal: cannot use bare repository '/tmp/git-discovery-lab.XXXXXX' (safe.bareRepository is 'explicit')
Blocked implicit bare repository discovery as expected
```

## Defense 1: `safe.bareRepository=explicit`

Introduced in Git 2.38, `safe.bareRepository` controls whether Git allows implicit discovery of bare repositories when `.git` is missing:

| Value | Behavior | Recommended Use |
| :--- | :--- | :--- |
| `all` (default) | Allows implicit bare-repository discovery anywhere | Legacy compatibility only |
| `explicit` | Refuses bare repositories unless `--git-dir` or `GIT_DIR` is specified | **All developer workstations and CI runners** |

Enable it globally on developer machines and CI agents:

```bash
git config --global safe.bareRepository explicit
```

When set to `explicit`, legitimate bare repositories on servers or local mirrors still work whenever you pass the path explicitly:

```bash
git --git-dir=/srv/git/app.git log -n 5
# or
GIT_DIR=/srv/git/app.git git log -n 5
```

Meanwhile, any accidental `cd` into a directory missing `.git` that contains forged `HEAD`, `config`, `objects/`, and `refs/` files fails immediately before `config` is parsed for `core.fsmonitor` or other hooks.

> [!IMPORTANT]
> `safe.bareRepository=explicit` also blocks a subtle nested-repository attack: if a cloned project contains a maliciously committed subdirectory with `HEAD`, `objects/`, `refs/`, and `config`, and the top-level `.git` is missing or you are outside it, Git cannot be tricked into treating that subdirectory as a bare repository.

## Defense 2: `safe.directory` Ownership Checks

Introduced in Git 2.35.2 (addressing CVE-2022-24765), `safe.directory` defends against a complementary scenario: a shared filesystem (such as `/tmp`, `/var`, or multi-user NFS) where another user created a `.git` directory or bare repository in a parent directory above your working directory.

Before Git parses the repository's `config` file, it checks whether the owner of the discovered repository directory matches the current effective user ID (on Windows, the current user or the Administrators group). If they do not match, Git aborts before reading `config`:

```text
fatal: detected dubious ownership in repository at '/shared/project'
To add an exception for this directory, call:

	git config --global --add safe.directory /shared/project
```

### Why `safe.directory = *` Is Dangerous

In containerized CI/CD pipelines (where files are checked out by UID `1000` on the host and mounted into a container running as `root` UID `0`), engineers frequently reach for the wildcard bypass:

```bash
# ANTI-PATTERN: disables ownership checks globally
git config --global safe.directory '*'
```

Setting `safe.directory = *` completely disables the ownership check for every directory on the machine. If an attacker shares a host volume, `/tmp`, or a build cache with another UID and plants a `.git` directory or bare repository there, Git will parse the attacker's `config` without warning.

Instead of `*`, apply one of these production-safe patterns:

- **Allowlist exact paths** in `/etc/gitconfig` or `~/.gitconfig`:
  ```bash
  git config --global --add safe.directory /workspace/repo
  ```
- **Match container UID/GID** to the workspace owner (`docker run --user "$(id -u):$(id -g)"`) so the ownership check passes naturally without exceptions.
- **Scope the exception to a single invocation** in ephemeral CI steps using `-c` or `GIT_CONFIG_PARAMETERS`:
  ```bash
  git -c safe.directory=/github/workspace status
  ```
- **Set `GIT_CEILING_DIRECTORIES`** on shared hosts to stop upward discovery before shared parent directories such as `/tmp` or `/home`:
  ```bash
  export GIT_CEILING_DIRECTORIES="/tmp:/var/tmp:/home"
  ```

## Hardening Checklist for Workstations and CI

1. **Require explicit bare-repository paths** everywhere: `git config --global safe.bareRepository explicit`.
2. **Never set `safe.directory = *`** on multi-user hosts, developer laptops, or shared CI runners; allowlist specific paths or align container UIDs.
3. **Keep Git patched** (Git 2.45+ or current distro security backports) to receive ongoing `fsmonitor`, submodule, and symlink discovery fixes.
4. **Set `GIT_CEILING_DIRECTORIES`** in CI runner environments and developer shell profiles so upward discovery stops at the workspace root.
5. **Audit `core.fsmonitor` in automation**: in high-security CI environments, override `core.fsmonitor` to empty (`git -c core.fsmonitor= status`) when inspecting untrusted pull requests or extracted artifacts.
