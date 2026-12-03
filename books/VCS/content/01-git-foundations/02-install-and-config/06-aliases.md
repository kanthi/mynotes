---
title: 'Git aliases: short commands that stay in Git'
---

# Git aliases: short commands that stay in Git

Git aliases map short subcommands under `git` to longer Git invocations or shell commands. Unlike shell aliases in `~/.bashrc` or `~/.zshrc`, Git aliases are defined in [Git configuration](02-config-layers.md) (`~/.config/git/config` or `~/.gitconfig`), work identically across Bash, Zsh, Fish, CI runners, and editor terminals, and preserve `git` tab-completion for options and branch names.

## Subcommand Aliases vs Shell (`!`) Aliases

Git supports two distinct alias forms:

1. **Subcommand aliases** expand directly into a `git` subcommand and its arguments.
2. **Shell aliases** start with `!` and pass the remainder of the string to `/bin/sh -c`.

```ini
[alias]
    # Subcommand aliases (executed directly by git)
    st = status -sb
    sw = switch
    unstage = restore --staged --
    last = log -1 HEAD --stat

    # Shell aliases (executed via sh -c)
    root = !pwd
    branches = !git branch --sort=-committerdate
```

Subcommand aliases are faster and safer because Git does not spawn an extra shell process. Any additional flags or pathspecs you pass on the command line are appended to the expanded command:

```bash
git st -uall
# Expands to: git status -sb -uall

git unstage src/main.py
# Expands to: git restore --staged -- src/main.py
```

> [!TIP]
> End aliases like `unstage = restore --staged --` with `--` so that filenames beginning with `-` or matching branch names are always treated as paths, never as options or revisions.

## How Shell (`!`) Aliases Execute

When an alias begins with `!`, Git runs `sh -c "<alias-body> \"$@\""` with specific environment guarantees that differ from normal shell aliases:

- **Working directory is the repository root.** Even if you run the alias from `services/api/handlers/`, Git `cd`s to the top-level worktree root before running `sh -c`.
- **`GIT_PREFIX` holds your original subdirectory.** If a shell alias needs to operate on the directory you invoked it from, read `"$GIT_PREFIX"`.
- **Arguments are appended after the command.** If your alias uses a pipeline (`|`), `&&`, or multiple commands, wrap it in a shell function `f() { ...; }; f` so positional arguments (`"$@"`) land in the right place instead of at the end of the last command in the pipeline.

```ini
[alias]
    # Wrong: "git search foo" runs "git log --oneline | grep foo" -> fails if foo is meant for log
    # Right: wrap in a function so "$@" is placed explicitly
    grep-log = "!f() { git log --oneline --grep=\"$1\"; }; f"

    # Respect the caller's subdirectory using GIT_PREFIX
    here-status = "!f() { cd \"${GIT_PREFIX:-.}\" && git status -sb .; }; f"
```

> [!NOTE]
> Inside `.gitconfig`, an alias containing quotes, `#`, or `;` must be wrapped in double quotes with inner double quotes escaped (`\"`). Editing `~/.config/git/config` directly is usually cleaner than escaping complex strings through `git config --global`.

## High-Value Production Aliases

The following `[alias]` block covers everyday inspection, staging, and branch hygiene without hiding destructive behavior behind short names:

```ini
[alias]
    # Status and diffs
    st = status -sb
    ds = diff --staged
    dw = diff --word-diff

    # Compact, readable history
    lg = log --graph --abbrev-commit --decorate --format=format:'%C(bold blue)%h%C(reset) - %C(bold green)(%ar)%C(reset) %C(white)%s%C(reset) %C(dim white)- %an%C(reset)%C(auto)%d%C(reset)'
    ll = log --oneline -n 20
    last = log -1 HEAD --stat

    # Safe staging and commits
    unstage = restore --staged --
    amend = commit --amend --no-edit
    fixup = commit --fixup

    # Branch visibility and cleanup
    recent = branch --sort=-committerdate --format='%(HEAD) %(color:yellow)%(refname:short)%(color:reset) - %(contents:subject) %(color:green)(%(committerdate:relative))%(color:reset)'
    gone = "!f() { git fetch --prune && git branch -vv | awk '/: gone]/{print $1}'; }; f"
```

Notice what `gone` does: it fetches with `--prune` and *prints* local branches whose upstream tracking branch has been deleted on the remote, rather than piping straight into `git branch -D`. Keeping destructive operations explicit prevents accidental deletion of unmerged local work.

### Setting Aliases from the Command Line

For simple aliases, `git config --global` writes directly to your user config file:

```bash
git config --global alias.st "status -sb"
git config --global alias.sw "switch"
git config --global alias.unstage "restore --staged --"
```

Verify all configured aliases at any time:

```bash
git config --get-regexp '^alias\.'
```

```text
alias.st status -sb
alias.sw switch
alias.unstage restore --staged --
```

## Debugging and Tracing Aliases

When an alias behaves unexpectedly, trace Git's expansion with `GIT_TRACE=1` or inspect the exact definition with `git config --show-origin`:

```bash
GIT_TRACE=1 git st
```

```text
20:14:02.118421 git.c:750               trace: exec: git-st
20:14:02.118890 run-command.c:657       trace: run_command: git-st
20:14:02.119105 git.c:362               trace: alias expansion: st => status -sb
20:14:02.119130 run-command.c:657       trace: run_command: git status -sb
```

To see which config file defines an alias (useful when system, global, and repository configs overlap):

```bash
git config --show-origin --get alias.st
```

```text
file:/home/user/.config/git/config	status -sb
```

## Common Failure Modes

- **Shadowing built-in Git commands:** Git silently ignores any alias whose name matches a built-in command (`status`, `commit`, `log`, `checkout`). For example, `alias.log = log --oneline` has no effect; use a distinct name such as `lg` or `ll`.
- **Quoting corruption via `git config`:** Passing nested single and double quotes to `git config --global alias.foo "..."` often strips or misplaces quotes in the shell before Git sees them. Check the resulting `[alias]` section in your config file or edit it directly with [your configured editor](05-editor-pager-difftool.md).
- **Relative path assumptions in `!` aliases:** Running `git my-script README.md` from `docs/` fails if `my-script` is a `!` alias that expects `README.md` relative to `docs/`, because Git changed the working directory to the repository root before executing the alias. Use `"$GIT_PREFIX"` when relative paths matter.
- **Unquoted `$1` with spaces:** Writing `!f() { git commit -m $1; }; f` breaks on commit messages containing spaces. Always double-quote parameter expansions (`"$1"`, `"$@"`).
- **Hidden destructive flags:** Aliasing `nuke = reset --hard` or `fpush = push --force` encourages muscle memory that bypasses safety checks like `--force-with-lease`. Keep dangerous commands verbose so you read them before pressing Enter.
