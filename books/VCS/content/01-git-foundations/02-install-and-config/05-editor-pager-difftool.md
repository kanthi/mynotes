---
title: Editor, Pager, and Difftool
---
# Editor, Pager, and Difftool

Git delegates interactive text editing, terminal pagination, and visual diff/merge resolution to external tools. Configuring blocking editor flags, TTY-safe pagers, and clean merge-tool defaults eliminates aborted commits, broken pipes, and leftover backup files.

## Configuring `core.editor`

Git selects an editor for commit messages, tag annotations, and `git rebase -i` using this precedence order (highest first):

1. `GIT_EDITOR` environment variable
2. `core.editor` Git config key
3. `VISUAL` environment variable
4. `EDITOR` environment variable
5. System fallback (`vi`)

### The Blocking Requirement

Git writes a temporary file (such as `.git/COMMIT_EDITMSG` or `.git/rebase-merge/git-rebase-todo`), launches the editor, and reads the file back **the moment the editor process exits**. Terminal editors (`nvim`, `vim`, `nano`) block automatically. GUI editors spawn a background window and return immediately unless you pass a wait flag:

```bash
# VS Code
git config --global core.editor "code --wait"

# Zed
git config --global core.editor "zed --wait"

# Sublime Text
git config --global core.editor "subl -n -w"

# Neovim
git config --global core.editor "nvim"
```

> [!CAUTION]
> If `core.editor` returns immediately without waiting for you to save and close the tab, `git commit` aborts with `Aborting commit due to empty commit message`, and `git rebase -i` reads an unmodified todo list and runs the entire rebase without pausing for your edits.

## Pagers: `less`, `delta`, and `difftastic`

By default, Git pipes long output (`log`, `diff`, `show`, `blame`) through `less` with `FRX` flags (`-F` quit if one screen, `-R` render ANSI colors, `-X` leave output on screen). Importantly, Git **only** invokes `core.pager` when stdout is an interactive terminal (TTY); when output is piped or redirected (`git diff > fix.patch`), Git bypasses the pager automatically.

### Syntax-Highlighted Diffs with `delta`

`delta` is the standard modern pager for Git, adding syntax highlighting, word-level diff emphasis, and optional side-by-side layout while preserving clean patch output when redirected:

```ini
# ~/.gitconfig
[core]
    pager = delta

[interactive]
    diffFilter = delta --color-only

[delta]
    navigate = true
    side-by-side = true
    line-numbers = true
```

### Structural AST Diffs with `difftastic`

Unlike line-based diffing, `difftastic` (`difft`) parses source code with Tree-sitter to compare syntax trees, ignoring formatting-only changes such as re-indented blocks or wrapped arguments.

Because `difft` is an external diff driver rather than a pager, configure it as an opt-in tool or via `GIT_EXTERNAL_DIFF=difft` rather than unconditionally setting `diff.external`:

```bash
# Run a one-off structural diff
GIT_EXTERNAL_DIFF=difft git diff HEAD~1

# Or register as a named difftool
git config --global diff.tool difftastic
git config --global difftool.difftastic.cmd 'difft "$LOCAL" "$REMOTE"'
git config --global difftool.prompt false
```

### Per-Command Pager Overrides

Disable pagination for short-output commands or bypass it in scripts:

```bash
git config --global pager.branch false
git config --global pager.status false

# Bypass pager for a single command in automation
git --no-pager log -n 5 --oneline
```

## Visual `difftool` and `mergetool`

When resolving complex three-way conflicts, configure a dedicated merge tool and disable `.orig` backup files so untracked artifacts do not clutter your working tree:

```ini
# ~/.gitconfig
[diff]
    tool = nvimdiff

[difftool]
    prompt = false

[merge]
    tool = nvimdiff

[mergetool]
    prompt = false
    keepBackup = false
```

For VS Code as a three-way merge editor:

```ini
[merge]
    tool = vscode

[mergetool "vscode"]
    cmd = code --wait --merge "$REMOTE" "$LOCAL" "$BASE" "$MERGED"
```

Run `git mergetool` during a conflict to open each conflicted path sequentially, then stage the resolved files and continue the merge or rebase.

## Common Failure Modes

- **Setting `diff.external = difft` globally**: Unlike `core.pager`, `diff.external` runs even when stdout is redirected to a file or pipe, breaking `git diff > patch.diff` and scripts that parse unified diff headers. Keep `difft` behind `GIT_EXTERNAL_DIFF` or `git difftool`.
- **Leftover `.orig` files after `git mergetool`**: By default `mergetool.keepBackup` is `true`, leaving `<file>.orig` in your working tree as untracked files that can be accidentally committed with `git add .`. Set `mergetool.keepBackup = false`.
- **SSH session launching a GUI editor**: If `core.editor` is set to `code --wait` in `~/.gitconfig` and you SSH into a headless server sharing that dotfile, `code` fails or hangs. Override locally per session with `GIT_EDITOR=nvim` or wrap editor selection in `EDITOR`.
