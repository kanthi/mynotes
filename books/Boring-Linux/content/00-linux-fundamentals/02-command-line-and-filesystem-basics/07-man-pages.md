---
title: 'Chapter 7: Man Pages'
---

# Chapter 7: Man Pages

Every well-behaved Linux command, system call, and configuration file ships with built-in offline documentation called **manual pages (`man` pages)**. Knowing how to search and navigate them is the single highest-leverage skill on any Linux server.

## Manual Sections

The same name often exists in multiple sections (for example, `passwd(1)` is the command while `passwd(5)` is the `/etc/passwd` file format):

| Section | Contents | Example |
|---------|----------|---------|
| `1` | User commands | `man 1 passwd`, `man 1 ls` |
| `2` | Linux kernel system calls | `man 2 open`, `man 2 fork` |
| `3` | C library functions | `man 3 printf`, `man 3 malloc` |
| `4` | Special files and `/dev` devices | `man 4 null`, `man 4 urandom` |
| `5` | File formats and `/etc` configs | `man 5 passwd`, `man 5 fstab` |
| `7` | Conventions, signals, overviews | `man 7 signal`, `man 7 hier` |
| `8` | System administration commands | `man 8 mount`, `man 8 useradd` |

## Searching Documentation (`apropos`, `whatis`, `whereis`, `mandb`)

```bash
man 5 passwd            # Open section 5 explicitly
man -a passwd           # View ALL matching sections sequentially
whatis passwd           # One-line summary for every section matching "passwd"
apropos "copy files"    # Keyword search across all man-page descriptions (same as `man -k`)
whereis sshd            # Locate binary, source, and man page paths
sudo mandb              # Rebuild the man-page search index after installing packages
```

Inside `man` (which uses `less` as its pager), press `/pattern` to search forward, `n`/`N` for next/previous match, `g`/`G` for top/bottom, and `q` to quit.
