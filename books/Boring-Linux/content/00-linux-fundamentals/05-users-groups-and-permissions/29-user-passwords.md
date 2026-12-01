---
title: 'Chapter 29: User Passwords'
---

# Chapter 29: User Passwords

Linux never stores plaintext passwords. Password hashes live in **`/etc/shadow`** (readable only by `root` / `shadow` group, mode `0640` or `0000`) using salted, memory-hard or multi-round key derivation algorithms (`yescrypt` `$y$` on Debian 13/Ubuntu 26.04 and RHEL/CentOS Stream 10, or SHA-512 `$6$`).

## Anatomy of `/etc/shadow`

```text
alice:$y$j9T$...salt...$...hash...:20050:0:90:7:::
```

Fields: `user : hash : last_changed (days since 1970-01-01) : min_days : max_days : warn_days : inactive_days : expire_date : reserved`.
- A hash prefix of `!` or `*` means password login is **locked** (SSH public-key login can still work unless the account itself is expired).

## Password Management, Hashing, and Aging (`passwd`, `chage`, `openssl`)

```bash
# Set or change a user's password
sudo passwd alice

# Lock / unlock password authentication
sudo passwd -l alice
sudo passwd -u alice

# Inspect and configure password aging with chage
sudo chage -l alice
sudo chage -M 90 -W 14 alice      # Max 90 days, warn 14 days before expiry
sudo chage -d 0 alice             # Force password change on next login

# Generate a salted SHA-512 crypt hash for automation / cloud-init
openssl passwd -6
```

Default password aging and hashing algorithms (`ENCRYPT_METHOD`, `PASS_MAX_DAYS`, `UID_MIN`) are configured globally in **`/etc/login.defs`**.
