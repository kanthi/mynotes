---
title: 'Chapter 30: User Profiles'
---

# Chapter 30: User Profiles

When a shell starts, it loads different startup files depending on whether it is a **login shell** (SSH login, TTY console, `su -`, `bash -l`) or an **interactive non-login shell** (opening a new terminal tab inside a desktop session or running `bash`).

## Bash Startup File Evaluation Order

### Interactive Login Shell

1. `/etc/profile` (system-wide, also sources `/etc/profile.d/*.sh`)
2. The **first** of these three files that exists in `$HOME`:
   - `~/.bash_profile`
   - `~/.bash_login`
   - `~/.profile` (default on Debian/Ubuntu, which typically sources `~/.bashrc`)
3. On logout: `~/.bash_logout`

### Interactive Non-Login Shell

1. `/etc/bash.bashrc` (Debian/Ubuntu) or `/etc/bashrc` (RHEL/CentOS)
2. `~/.bashrc`

## Best Practice: Keep Environment vs. Interactive Settings Clean

- Put **exported environment variables** (`PATH`, `EDITOR`, `LANG`) in `~/.profile` or `~/.bash_profile` so they are initialized once per login session.
- Put **aliases, functions, prompt (`PS1`), and `shopt` settings** in `~/.bashrc`, and have `~/.bash_profile` source `~/.bashrc` so SSH login shells and local terminal tabs behave identically:

```bash
# Inside ~/.bash_profile
if [[ -f "$HOME/.bashrc" ]]; then
    source "$HOME/.bashrc"
fi
```
