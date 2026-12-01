---
title: 'Chapter 33: Advanced File Permissions'
---

# Chapter 33: Advanced File Permissions

Beyond the nine standard `rwxrwxrwx` bits, Linux provides three **special permission bits** occupying the leading octal digit: **setuid (`4`)**, **setgid (`2`)**, and the **sticky bit (`1`)**.

## Special Permission Bits Reference

| Bit | Octal | Letter | On Executable File | On Directory |
|-----|-------|--------|--------------------|--------------|
| **Setuid (SUID)** | `4000` | `s`/`S` in user `x` | Process runs with the **file owner's** effective UID (e.g., `/usr/bin/passwd`) | Ignored on Linux |
| **Setgid (SGID)** | `2000` | `s`/`S` in group `x` | Process runs with the **file group's** effective GID | New files/subdirs automatically **inherit the directory's group**! |
| **Sticky bit** | `1000` | `t`/`T` in other `x` | Ignored on modern Linux | Only the **file owner**, directory owner, or `root` can delete/rename files inside (e.g., `/tmp` is `1777`) |

(A lowercase `s`/`t` means the underlying `x` bit is set; an uppercase `S`/`T` warns that `x` is **not** set.)

## Practical Examples: Shared Team Directory and Auditing SUID

```bash
# Shared team folder: group-inherited (SGID 2) + delete-protected (sticky 1) -> 3770
sudo mkdir -p /srv/team-share
sudo chgrp devops /srv/team-share
sudo chmod 3770 /srv/team-share

# Security audit: list all SUID/SGID binaries on the system
sudo find / -xdev \( -perm -4000 -o -perm -2000 \) -type f -ls 2>/dev/null
```
