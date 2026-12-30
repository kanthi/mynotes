---
title: Intro
---

# Intro

Navigate the filesystem, create and move data, inspect metadata, search by name or content, and manage permissions (mode bits, ACLs, and attributes). This is the daily CLI surface for almost every task.

## Commands in this part

| Command | Role |
|---------|------|
| [`pwd`](01-pwd.md) | pwd (print working directory) writes the absolute path of the current directory. |
| [`cd`](02-cd.md) | cd (change directory) sets the shell’s current working directory. |
| [`ls`](03-ls.md) | ls lists directory contents. |
| [`tree`](04-tree.md) | tree prints a directory hierarchy as an indented tree. |
| [`mkdir`](05-mkdir.md) | mkdir (make directory) creates new directories. |
| [`rmdir`](06-rmdir.md) | rmdir removes empty directories only. |
| [`touch`](07-touch.md) | touch updates file timestamps and, by default, creates empty files that do not exist. |
| [`cp`](08-cp.md) | cp copies files and directories. |
| [`mv`](09-mv.md) | mv renames or moves files and directories. |
| [`rm`](10-rm.md) | rm removes directory entries (unlinks files). |
| [`cat`](11-cat.md) | cat (concatenate) reads files sequentially and writes them to standard output. |
| [`less`](12-less.md) | less is a pager: it displays text one screen at a time with searching, scrolling both ways, and optional follow mode. |
| [`more`](13-more.md) | more is a simple historical pager that displays text one screen at a time. |
| [`chmod`](14-chmod.md) | chmod changes file mode bits (permissions) and special bits (setuid, setgid, sticky). |
| [`chown`](15-chown.md) | chown (change owner) sets the user and/or group ownership of files and directories. |
| [`stat`](16-stat.md) | stat displays detailed inode metadata: size, ownership, mode, timestamps, device/inode numbers, links, and… |
| [`file`](17-file.md) | file classifies files by inspecting content magic (and optionally the filesystem type), not just the name extension. |
| [`find`](18-find.md) | find walks a directory tree and selects files by name, type, time, size, permissions, and more. |
| [`fd`](19-fd.md) | fd is a fast, user-friendly alternative to find. |
| [`locate`](20-locate.md) | locate finds files by name using a prebuilt database (historically mlocate; on modern Ubuntu often plocate). |
| [ripgrep (rg)](21-rg.md) | ripgrep (rg) recursively searches the filesystem for a regex pattern. |
| [`ln`](22-ln.md) | ln creates links: hard links (default) or symbolic links (-s). |
| [`readlink`](23-readlink.md) | readlink prints the target of a symbolic link, or with GNU flags like -f/-e/-m, canonicalizes paths by resolving… |
| [`realpath`](24-realpath.md) | realpath prints the resolved absolute path of each argument, expanding . |
| [`basename`](25-basename.md) | basename strips the directory portion (and optionally a suffix) from a path, leaving the final component. |
| [`dirname`](26-dirname.md) | dirname removes the last path component, returning the directory portion of a path. |
| [`which`](27-which.md) | which locates executables by searching the PATH environment variable and printing the path of the first match. |
| [alias / unalias](28-alias.md) | alias is a shell builtin that creates command shortcuts in the current shell session. |
| [`install`](29-install.md) | install copies files with explicit mode (and optional owner/group) and can create destination directories. |
| [`df`](30-df.md) | df reports filesystem disk space usage for mounted filesystems. |
| [`du`](31-du.md) | du estimates file and directory space usage by walking the tree. |
| [`bat`](32-bat.md) | bat is a modern cat replacement with syntax highlighting, git integration, line numbers, and automatic paging. |
| [`eza`](33-eza.md) | eza is a modern replacement for ls (community successor to exa) with colors, git status, icons (optional), tree… |
| [`sha256sum`](34-sha256sum.md) | sha256sum computes or verifies SHA-256 message digests. |
| [`base64`](35-base64.md) | base64 encodes binary data to ASCII text, or decodes it back. |
| [`cmp`](36-cmp.md) | cmp compares two files byte by byte. |
| [getfacl / setfacl](37-getfacl.md) | POSIX ACLs extend the classic owner/group/other mode bits with named user and group entries. |
| [chattr / lsattr](38-chattr.md) | chattr sets ext file attributes (immutable, append-only, no-dump, etc.); lsattr lists them. |
| [`xxd`](39-xxd.md) | xxd creates a hex dump of a file (or stdin) and can reverse a dump back to binary. |
| [`strings`](40-strings.md) | strings extracts printable character sequences from binary files. |
| [`namei`](42-namei.md) | namei walks a path component by component, showing whether each element is a file, directory, or symlink — and… |
| [`umask`](43-umask.md) | umask sets the file mode creation mask for the current shell: bits that are turned *off* when new files and… |
| [inotify / fanotify](44-inotify-fanotify.md) | inotify and fanotify deliver filesystem change events without polling: watches, overflow, limits, and the editor-save trap. |

## Which tool should I use?

| Task | Classic / Portable | Modern / Fast | Notes |
|------|--------------------|---------------|-------|
| List files | `ls -la` | `eza -la --git` | Use `ls` in scripts |
| Read / page a file | `cat` / `less` | `bat` | `bat` auto-pages and highlights code |
| Find files by name/type | `find . -name '*.log'` | `fd '\.log$'` | `find` handles complex time/perm predicates |
| Find files anywhere (indexed) | `locate` / `plocate` | — | Instant, but skips brand-new files until `updatedb` |
| Search file contents | `grep -rn` | [`rg`](21-rg.md) | `rg` skips `.git`, binaries, and `.gitignore`d files |
| Debug path permission errors | `ls -ld` on each dir | `namei -l /path/to/file` | `namei` shows every symlink and mode bit in one shot |

## Pipeline Recipes

```bash
# 1. Find the 10 largest directories under /var without crossing filesystems
sudo du -xhd1 /var | sort -hr | head -n 10

# 2. Safely delete old temp files (handles spaces/newlines in names)
find /tmp/builds -type f -mtime +14 -print0 | xargs -0 rm -f

# 3. Verify a downloaded ISO/tarball checksum
sha256sum -c SHA256SUMS --ignore-missing
```

## Suggested starting points

1. Orientation: `pwd`, `ls`, `cd`, `tree` / `eza`.
2. Mutate carefully: `cp`, `mv`, `rm`, `mkdir` (prefer dry-run / backups when unsure).
3. Permissions: `chmod`, `chown`, then ACLs (`getfacl`) or attributes (`chattr`/`lsattr`) when modes are not enough.
4. Find things: `find` or `fd` for live trees; `locate` for indexed names; `rg` for content.
5. Space: `df`, `du` (and later Storage tools like `ncdu`).
6. React to changes: inotify / fanotify (`tail -F`, watchers, `max_user_watches`) instead of polling loops.

## Related parts

- Storage and filesystems — block devices, mounts, LVM
- Text and pipes — process file contents
- Security — SELinux labels when DAC is not the issue

Continue with the individual command pages in this part.
