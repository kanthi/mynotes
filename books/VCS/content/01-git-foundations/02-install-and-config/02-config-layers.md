---
title: Config Layers
---
# Config Layers

Git reads configuration from multiple scopes in a strict precedence order, merging values on every command invocation. Knowing which file wins—and why repository-tracked files cannot override local execution settings—prevents both configuration drift and arbitrary code execution when cloning untrusted repositories.

## Precedence Hierarchy

From lowest priority to highest priority (later layers override earlier ones):

| Scope | File Path | Flag | Typical Use |
| :--- | :--- | :--- | :--- |
| **System** | `/etc/gitconfig` (or `$(prefix)/etc/gitconfig`) | `--system` | Machine-wide defaults, `safe.directory` |
| **Global (XDG)** | `$XDG_CONFIG_HOME/git/config` (`~/.config/git/config`) | `--global` | User-wide defaults (XDG-compliant) |
| **Global (Home)** | `~/.gitconfig` | `--global` | User-wide defaults (overrides XDG if both exist) |
| **Local** | `.git/config` | `--local` | Per-repository remotes, branches, overrides |
| **Worktree** | `.git/config.worktree` | `--worktree` | Per-worktree overrides (requires `extensions.worktreeConfig`) |
| **Command / Env** | `git -c key=val`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` | `-c` | One-off overrides in scripts and CI |

> [!NOTE]
> Git 2.46 introduced subcommand syntax for `git config` (`git config list`, `git config get`, `git config set`, `git config unset`). Both `git config --list` and `git config list` work in current Git versions.

## Inspecting Origins and Effective Values

When a setting behaves unexpectedly, trace the exact file and scope that defined it:

```bash
# Show every active setting, its scope, and the file it came from
git config --list --show-origin --show-scope

# Query the effective value of a single key
git config --get --show-origin user.email

# List all values for a multi-valued key (such as remote.origin.fetch)
git config --get-all remote.origin.fetch
```

For multi-valued keys (such as `url.<base>.insteadOf` or `remote.origin.fetch`), a later config file appends to earlier values unless it resets the list with an empty assignment (`key =` in the INI file).

## Conditional Includes (`includeIf`)

In production, engineers frequently maintain separate identities, signing keys, and settings for work versus personal or open-source repositories. Use `includeIf` in `~/.gitconfig` to load extra config files dynamically based on directory path, active branch, or remote URL:

```ini
# ~/.gitconfig
[user]
    name = Ada Lovelace
    useConfigOnly = true

[includeIf "gitdir:~/work/"]
    path = ~/.config/git/work.inc

[includeIf "gitdir:~/oss/"]
    path = ~/.config/git/oss.inc

# Match by remote URL regardless of where the repo was cloned (Git 2.36+)
[includeIf "hasconfig:remote.*.url:git@github.com:acme-corp/**"]
    path = ~/.config/git/work.inc
```

```ini
# ~/.config/git/work.inc
[user]
    email = ada@acme-corp.example
    signingkey = ~/.ssh/id_ed25519_work.pub
```

> [!WARNING]
> A `gitdir:` pattern ending in a slash (like `~/work/`) automatically matches everything inside `~/work/**`. If you omit the trailing slash (`gitdir:~/work`), Git treats it as an exact directory match and will **not** match repositories nested inside `~/work/service-a/`. Use `gitdir/i:` on macOS or Windows for case-insensitive path matching.

## Worktree-Specific Configuration

By default, all linked worktrees share `.git/config`. To give each worktree its own sparse-checkout or config overrides:

```bash
git config extensions.worktreeConfig true
git config --worktree user.email "ada+experiment@acme-corp.example"
```

## Security Boundary: Why `.git/config` Is Never Cloned

You cannot commit `.git/config` into a repository. Git settings include executable hooks and helpers such as `core.fsmonitor`, `core.sshCommand`, `diff.*.textconv`, and `filter.*.clean`. If a remote repository could ship its own `.git/config`, running `git clone` or `git status` would execute arbitrary shell commands on your machine.

For shared machines and containers where repository directories are owned by another UID (for example, `root` inside a Docker container or CI runner), Git 2.35.2+ refuses to read `.git/config` from untrusted directories unless explicitly allowed:

```bash
# Allow a specific repository directory
git config --global --add safe.directory /workspace/app

# Or disable the ownership check in isolated ephemeral CI containers only
git config --global --add safe.directory '*'
```

## Common Failure Modes

- **Both `~/.gitconfig` and `~/.config/git/config` exist**: Git reads `~/.config/git/config` first and `~/.gitconfig` second, so edits to the XDG file are silently overridden by `~/.gitconfig`. Consolidate into one file.
- **Forgetting `extensions.worktreeConfig = true`**: Running `git config --worktree` without enabling the extension writes to `.git/config.worktree` (or fails depending on version) while `.git/config` remains shared or unisolated.
- **Unquoted `~` or missing trailing `/` in `includeIf`**: Verify your `includeIf` actually matched by running `git config --show-origin user.email` inside a target repository.
