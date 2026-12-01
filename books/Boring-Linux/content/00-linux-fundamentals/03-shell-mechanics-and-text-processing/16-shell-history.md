---
title: 'Chapter 16: Shell History'
---

# Chapter 16: Shell History

Bash records interactive commands in memory and persists them to `$HISTFILE` (default `~/.bash_history`) on exit. Mastering history search turns repetitive administration into two keystrokes.

## Searching and Reusing Commands

| Shortcut / Syntax | Action |
|-------------------|--------|
| `history` / `history 20` | Display numbered history (or last 20 entries) |
| **`Ctrl+r`** | Interactive reverse incremental search (press `Ctrl+r` again for older matches, `Enter` to run, `Right` to edit) |
| `!!` | Re-run the previous command (e.g., `sudo !!`) |
| `!n` | Re-run history entry number `n` |
| `!prefix` | Re-run the most recent command starting with `prefix` (tip: append `:p` like `!ssh:p` to **print without running** first!) |
| `!$` or **`Alt+.`** | Insert the **last argument** of the previous command |

## Configuring History Variables (`~/.bashrc`)

```bash
# Keep 10,000 commands in memory and 20,000 on disk
export HISTSIZE=10000
export HISTFILESIZE=20000
export HISTFILE="$HOME/.bash_history"

# Ignore duplicate lines and commands prefixed with a leading space
export HISTCONTROL=ignoreboth:erasedups

# Record ISO timestamps alongside every command
export HISTTIMEFORMAT='%F %T '

# Append to history file instead of overwriting when multiple terminals close
shopt -s histappend
```

> [!TIP]
> With `HISTCONTROL=ignoreboth`, starting a command with a single leading space (` export TOKEN=...`) keeps sensitive commands out of `~/.bash_history`.
