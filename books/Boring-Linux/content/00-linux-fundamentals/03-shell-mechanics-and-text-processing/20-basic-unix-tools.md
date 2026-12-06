---
title: 'Chapter 20: Basic Unix Tools'
---

# Chapter 20: Basic Unix Tools

Beyond text filters, daily Linux work depends on three utility families: **finding files** (`find`, `locate`), **time measurement and scheduling** (`date`, `cal`, `sleep`, `time`), and **compression/archiving** (`gzip`, `bzip2`, `xz`, `tar`).

## Finding Files: `find` vs. `locate`

- **`find`** walks the live directory tree in real time (100% up to date, rich predicates by name, type, size, mtime, permissions):

```bash
# Find .conf files under /etc modified in the last 7 days
find /etc -type f -name '*.conf' -mtime -7 2>/dev/null

# Find files larger than 100 MiB and print human-readable sizes
find /var/log -type f -size +100M -exec ls -lh {} +
```

- **`locate`** queries a pre-built index database (updated via `sudo updatedb` using `plocate`/`mlocate`): instant results, but may miss files created seconds ago.

## Time Utilities (`date`, `cal`, `sleep`, `time`)

```bash
date -u '+%Y-%m-%dT%H:%M:%SZ'   # ISO-8601 UTC timestamp (ideal for logs & backups)
date -d 'next friday' '+%F'     # Relative date arithmetic (GNU date)
cal -3                          # Previous, current, and next month calendar
sleep 2.5                       # Pause execution for 2.5 seconds
time grep -r "root" /etc 2>/dev/null   # Measure real (wall), user, and sys CPU time
```

## Compression (`gzip`, `bzip2`, `xz`, `zstd`) and `tar`

Single-file compressors replace the original file (unless `-k` keep is passed); pair them with `tar` to archive directories:

| Tool | Extension | Speed | Compression Ratio | `tar` Flag |
|------|-----------|-------|-------------------|------------|
| `gzip` / `gunzip` | `.gz` | Fast | Moderate | `-z` (`tar -czf`) |
| `bzip2` / `bunzip2` | `.bz2` | Slower | Better than gzip | `-j` (`tar -cjf`) |
| `xz` / `unxz` | `.xz` | Slowest | Highest | `-J` (`tar -cJf`) |
| `zstd` | `.zst` | Very fast | High | `--zstd` |

```bash
gzip -k access.log              # Compress while keeping original (-k)
zcat access.log.gz | head       # Inspect compressed log without decompressing to disk
tar -czf etc-backup.tar.gz /etc/ssh
tar -tzf etc-backup.tar.gz      # List archive contents before extracting!
```

## Choose terminal helpers by the task

A small set of focused tools can shorten common workflows without replacing the underlying shell model: `rg` and `fd` search text and paths, `fzf` filters a list interactively, `zoxide` learns frequently used directories, `eza` adds a configurable long or tree view, and `bat` provides highlighted file display and paging. For inspection, pair `jq` with JSON and `yq` with YAML; use `btop`, `lsof`, or `ncdu` when their specific view answers the question. Install only tools you will use, keep standard commands available in scripts, and check shell quoting before placing an interactive command's output into an argument.

For repository structure, `tree` or a bounded `find` can show hierarchy; exclude generated and dependency directories so the result remains useful. Save output as a review artifact only when the tree is part of the task, rather than treating it as a substitute for the file index. The [modern Linux toolkit overview](https://freedium-mirror.cfd/blog.stackademic.com/the-modern-linux-toolkit-7-workflows-20-tools-and-the-hidden-gems-most-lists-miss-46fac539931f), [Bash project tree guide](https://freedium-mirror.cfd/levelup.gitconnected.com/how-to-visualise-your-project-structure-in-bash-a6c53bf585dd), and focused guides to [fzf](https://freedium-mirror.cfd/blog.stackademic.com/fzf-the-terminal-tool-that-makes-everything-searchable-4888eed19951), [zoxide](https://freedium-mirror.cfd/medium.com/@bektiaw/zoxide-a-faster-way-to-navigate-than-cd-12ef30ecafca), [eza](https://freedium-mirror.cfd/medium.com/@bektiaw/eza-guide-modern-ls-for-modern-devs-2b234f64f6d7), and [bat](https://freedium-mirror.cfd/medium.com/@bektiaw/bat-the-stylish-alternative-to-linuxs-cat-command-488e941ca56c) give command examples.
