---
title: Intro
---

# Intro

Create and modify accounts, password aging, groups, and privilege elevation. Prefer `sudo` for policy-controlled admin work; use account tools carefully on production identity stores.

## Commands in this part

| Command | Role |
|---------|------|
| [`sudo`](01-sudo.md) | sudo runs a command as another user (default: root) according to policy in /etc/sudoers and /etc/sudoers.d/*. |
| [`visudo`](02-visudo.md) | visudo safely edits the sudoers configuration (/etc/sudoers and files under /etc/sudoers.d/). |
| [`useradd`](03-useradd.md) | useradd creates a new user account and related system entries (/etc/passwd, /etc/shadow, /etc/group as needed). |
| [`usermod`](04-usermod.md) | usermod modifies an existing user account: shell, home, groups, UID, lock state, expiry, and more. |
| [`userdel`](05-userdel.md) | userdel deletes a user account from the system. |
| [`passwd`](06-passwd.md) | passwd sets or changes user passwords and can lock/unlock accounts or expire passwords. |
| [`chage`](07-chage.md) | chage (change age) views and modifies password aging policy for a user: last change date, minimum/maximum days… |
| [`groupadd`](08-groupadd.md) | groupadd creates a new group entry in the local group database (/etc/group, and /etc/gshadow when used). |
| [`groupmod`](09-groupmod.md) | groupmod modifies an existing group: rename it, change its GID, or adjust related attributes depending on the… |
| [`groupdel`](10-groupdel.md) | groupdel deletes a group from the system group database (typically /etc/group and /etc/gshadow). |
| [`getent`](11-getent.md) | getent queries Name Service Switch (NSS) databases—the same view applications get via glibc: local files, LDAP/SSSD,… |
| [`su`](12-su.md) | su (“substitute user”) starts a shell or runs a command as another user. |
| [`sudo-rs`](13-sudo-rs.md) | sudo-rs is the Rust sudo that is `/usr/bin/sudo` on Ubuntu 25.10+; what differs from C sudo, the password-feedback default, and a sudoers preflight before upgrading. |


## Suggested starting points

1. Elevation: `sudo`, `visudo`, `su`. On Ubuntu 25.10 and later, read `sudo-rs` before relying on C-sudo-only sudoers syntax.
2. Accounts: `useradd`/`usermod`/`userdel`, `passwd`, `chage`.
3. Groups: `groupadd`/`groupmod`/`groupdel`.
4. Lookups: `getent` (works with NSS/LDAP backends, not only local files).

## Related parts

- Security — SELinux contexts when access still fails
- Files and paths — ownership and modes
- Services and runtime — run daemons as dedicated users

Continue with the individual command pages in this part.
