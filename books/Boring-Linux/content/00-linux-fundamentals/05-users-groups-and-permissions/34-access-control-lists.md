---
title: 'Chapter 34: Access Control Lists'
---

# Chapter 34: Access Control Lists

Standard POSIX permissions support only **one** owner and **one** group per file. **POSIX Access Control Lists (ACLs)** extend that model so you can grant fine-grained `rwx` permissions to multiple specific users and groups on the same file or directory—without creating dozens of single-purpose groups.

## Filesystem Support and `/etc/fstab`

Modern `ext4`, `xfs`, and `btrfs` filesystems enable ACLs by default on Debian 13, Ubuntu 26.04, and CentOS Stream 10. On older mounts or explicit `/etc/fstab` entries, verify `acl` is enabled (`tune2fs -l /dev/sda1 | grep "Default mount options"`).

## Managing ACLs with `getfacl` and `setfacl`

When a file has extended ACLs, `ls -l` displays a trailing **`+`** sign (`-rw-r-----+`):

```bash
# Grant user `auditor` read-only access to a private log directory
setfacl -m u:auditor:rx /var/log/app

# Set a DEFAULT ACL (-d) on a directory so all future files inherit it automatically
setfacl -d -m g:devops:rwX /srv/team-share

# Inspect all ACL entries and the effective mask
getfacl /srv/team-share

# Remove a specific user entry (-x) or strip all extended ACLs (-b)
setfacl -x u:auditor /var/log/app
setfacl -b /var/log/app
```

### The ACL Mask (`mask::`)

The **`mask`** entry sets the **maximum effective permissions** for named users, the owning group, and named groups. Note that running `chmod g=...` on an ACL-enabled file modifies the **ACL mask** rather than just the owning group! Desktop users can also inspect and edit ACLs graphically with **`eiciel`**.
