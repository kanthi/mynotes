---
title: 'Chapter 12: Commands and Arguments'
---

# Chapter 12: Commands and Arguments

Before Bash runs a single program, it parses your command line through a strict pipeline: **tokenizing whitespace**, **expanding quotes, variables, and globs**, **resolving aliases/builtins/PATH**, and finally passing an `argv[]` array to `execve()`.

## Quoting Rules: Single vs. Double Quotes

| Syntax | Preserves Whitespace? | Expands `$VAR` and `$(cmd)`? | Expands Globs (`*`)? |
|--------|-----------------------|------------------------------|----------------------|
| Unquoted | No (word-split on `$IFS`) | Yes | Yes |
| `"double quotes"` | **Yes** | **Yes** | No |
| `'single quotes'` | **Yes** | **No** (100% literal) | No |

```bash
name="Linux Admin"
echo Hello     World      # Unquoted whitespace collapses -> "Hello World"
echo "Hello   $name"      # Preserves spaces + expands $name -> "Hello   Linux Admin"
echo 'Hello   $name'      # Completely literal -> "Hello   $name"
```

## Builtins, Aliases, Functions, and External Commands

Bash resolves a command name in this exact order: **alias -> shell keyword -> shell function -> builtin -> `$PATH` binary**.

```bash
type cd ls grep ll         # Shows exact resolution (builtin, alias, or /usr/bin/...)
type -a echo               # Lists BOTH the shell builtin and /usr/bin/echo
which ls                   # Searches $PATH only (ignores builtins/aliases)

alias ll='ls -lah'         # Create alias
unalias ll                 # Remove alias
\ls                        # Prefix with backslash to bypass an alias once
```

## Watching Shell Expansion Live (`set -x`)

Enable `set -x` (xtrace) in an interactive shell or script to watch the exact expanded arguments Bash passes to each command (disable with `set +x`):

```bash
set -x
echo "User is $USER in $(pwd)"
set +x
```
