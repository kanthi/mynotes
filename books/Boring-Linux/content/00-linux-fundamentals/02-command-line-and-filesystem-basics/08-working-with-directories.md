---
title: 'Chapter 8: Working with Directories'
---

# Chapter 8: Working with Directories

Linux organizes every file under a single inverted tree rooted at `/`. Navigating quickly without typos relies on understanding absolute vs. relative paths, special directory shortcuts, and Tab completion.

## Absolute vs. Relative Paths

- **Absolute path:** Starts with `/` (e.g., `/etc/systemd/system`). Always points to the same location regardless of your current directory.
- **Relative path:** Does **not** start with `/` (e.g., `logs/app.log` or `../backup`). Resolved relative to your current working directory (`pwd`).

### Directory Shortcuts

| Shortcut | Meaning |
|----------|---------|
| `.` | Current directory |
| `..` | Parent directory |
| `~` | Your home directory (`$HOME`) |
| `-` | Previous working directory (`cd -` toggles back and forth!) |

## Essential Directory Commands

```bash
pwd                        # Print current working directory
cd /var/log                # Change to absolute path
cd ..                      # Move up one level
cd -                       # Jump back to previous directory
cd                         # Jump directly to $HOME

ls -la                     # Long listing including hidden dotfiles (.*)
ls -lh --time-style=long-iso   # Human-readable sizes + ISO timestamps
ls -lt                     # Sort newest modified first

mkdir -p projects/api/src  # Create nested directories without error if existing
rmdir empty_dir            # Remove ONLY an empty directory (safe!)
```

> [!TIP]
> Press **Tab** once to auto-complete a unique path or command, and **Tab twice** to list all matching candidates. Tab completion prevents 90% of typos and reveals exact filenames (including spaces and case).
