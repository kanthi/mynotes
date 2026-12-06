---
title: 'Chapter 14: Shell Variables'
---

# Chapter 14: Shell Variables

Bash distinguishes between **shell variables** (local to the current shell process) and **environment variables** (marked with `export` so child processes inherit them across `fork()`/`execve()`).

## Creating, Exporting, and Unsetting Variables

Never put spaces around `=` when assigning a variable:

```bash
APP_ENV=staging            # Shell variable only (child processes do NOT see it)
export APP_ENV             # Promote to environment variable
export EDITOR=vim          # Assign and export in one step

env                        # List all exported environment variables
set | head -n 20           # List ALL shell variables + functions (verbose)
unset APP_ENV              # Delete variable completely

# Pass a one-shot environment variable to a single command only:
LC_ALL=C sort data.txt
```

## Key System Variables (`$PATH`, `$PS1`, `$HOME`, `$USER`)

| Variable | Purpose |
|----------|---------|
| `$PATH` | Colon-separated directories searched for external executables (e.g., `/usr/local/bin:/usr/bin:/bin`) |
| `$PS1` | Primary interactive prompt string (supports `\u` user, `\h` host, `\w` working dir) |
| `$HOME` | Current user's home directory |
| `$PWD` / `$OLDPWD` | Current and previous working directories |
| `$LANG` / `$LC_ALL` | Locale controlling sorting order, character encoding (UTF-8), and messages |

```bash
# Prepend a personal bin directory to $PATH cleanly
export PATH="$HOME/.local/bin:$PATH"

# Customize prompt to show user@host:dir$
export PS1='\u@\h:\w\$ '
```

## Environment variables as process context

Environment variables are inherited configuration passed from a parent process to a child. `PATH`, `HOME`, `SHELL`, `LANG`, `TMPDIR`, and `EDITOR` affect common command behavior; variables such as `LD_PRELOAD` and shell startup settings can also alter execution and deserve extra scrutiny during incident response. Inspect only the relevant names (`printf '%s\n' "$PATH"`, `env | sort`) because dumping an entire environment can expose credentials. Set variables narrowly for a command or service, and avoid treating user-controlled environment values as trusted input in privileged programs. Further reading: [Linux environment variables and security context](https://dhanushnehru.medium.com/25-linux-environment-variables-every-hacker-knows-and-most-developers-ignore-2ea08b9459c8).
