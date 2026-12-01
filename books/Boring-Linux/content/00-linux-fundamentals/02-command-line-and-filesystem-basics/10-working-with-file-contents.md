---
title: 'Chapter 10: Working with File Contents'
---

# Chapter 10: Working with File Contents

Choosing the right viewer prevents flooding your terminal with 500 MB of logs or corrupting your TTY with binary escape sequences.

## Core Inspection Commands

| Command | Best For | Key Flags / Shortcuts |
|---------|----------|-----------------------|
| `cat` | Short files or concatenating files into a pipeline | `cat -n` (line numbers), `cat -A` (show tabs `^I` and line endings `$`) |
| `tac` | Printing a file in reverse line order (last line first) | `tac /var/log/auth.log \| head -n 20` |
| `head` | First *N* lines (default 10) | `head -n 25 file.csv`, `head -c 64 file.bin` |
| `tail` | Last *N* lines (default 10) or live log following | `tail -n 50 app.log`, `tail -F app.log` (survives log rotation!) |
| `less` | Large text files — fast paging, search, zero full-file read | `/pattern`, `?reverse`, `G` (end), `F` (live follow like `tail -f`), `q` |
| `more` | Minimal forward-only pager on rescue systems | Prefer `less` whenever available |
| `strings` | Extracting printable ASCII/UTF-8 text from binary ELF files | `strings -n 8 /usr/bin/ls \| head` |

```bash
# Follow a live log file even across logrotate truncation/renaming
tail -F /var/log/syslog

# Inspect lines 100 through 120 of a large file cleanly
sed -n '100,120p' huge.log

# Safely check human-readable embedded strings inside an executable
strings -n 6 /bin/echo | head -n 15
```
