---
title: 'Chapter 15: Shell Embedding and Options'
---

# Chapter 15: Shell Embedding and Options

**Command substitution** embeds the `stdout` of one command directly as arguments inside another command, while **shell options** (`set` and `shopt`) let you tune Bash's safety and error-handling behavior.

## Command Substitution: `$(...)` vs. Backticks

Always prefer modern **`$(command)`** over legacy backticks `` `command` ``: `$(...)` nests cleanly and handles inner quotes without backslash gymnastics.

```bash
# Embed command output directly into filenames and strings
tar -czf "logs-$(date +%Y-%m-%d).tar.gz" /var/log/nginx

# Nesting works cleanly with $(...)
echo "Kernel package: $(dpkg -S "$(readlink -f /boot/vmlinuz)" 2>/dev/null || uname -r)"
```

Notice that `$(...)` strips trailing newlines from the captured output, and you should almost always wrap `"$(...)"` in double quotes so filenames containing spaces are not split into separate arguments.

## Essential Shell Behavior Flags (`set`)

Inspect currently enabled flags with `echo $-` or `set -o`. Enable a flag with `set -<flag>` and disable it with `set +<flag>`:

| Flag | Long Name (`set -o`) | Effect |
|------|----------------------|--------|
| `-e` | `errexit` | Exit immediately if a simple command exits non-zero |
| `-u` | `nounset` | Treat referencing an unset variable as an error |
| `-o pipefail` | `pipefail` | A pipeline fails if **any** stage fails (not just the last command!) |
| `-x` | `xtrace` | Print each expanded command before executing it |
| `-C` | `noclobber` | Refuse to overwrite existing files with `>` (override with `>\|`) |
| `-o vi` / `-o emacs` | `vi` / `emacs` | Switch interactive command-line editing keybindings |
