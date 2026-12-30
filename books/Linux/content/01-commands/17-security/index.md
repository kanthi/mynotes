---
title: Intro
---

# Intro

SELinux mode and file labels (Fedora/RHEL-family), AppArmor status (`aa-status` on Ubuntu/Debian/openSUSE), Linux file capabilities, Fail2ban (`fail2ban-client`), OpenPGP (`gpg`) for encrypt/sign/verify, modern file encryption with `age`, io_uring/seccomp policy, and unprivileged Landlock sandboxes from `setpriv`. Use `age` for operator file encryption (small keys, pipes, multi-recipient); use `gpg` when you need OpenPGP signatures or verifying signed checksum lists before trusting downloads. Use Landlock when a process should impose an extra filesystem (and, from ABI 4, TCP) allow-list on itself.

## Commands in this part

| Command | Role |
|---------|------|
| [`getenforce`](01-getenforce.md) | Prints the current SELinux mode: Enforcing, Permissive, or Disabled. |
| [`setenforce`](02-setenforce.md) | Switches SELinux between Enforcing (1) and Permissive (0) until reboot (or until changed again). |
| [`restorecon`](03-restorecon.md) | Restores the default SELinux file contexts for paths based on policy file-context rules. |
| [`getcap` / `setcap`](04-getcap.md) | Linux file capabilities grant subsets of root privilege to executables. |
| [`gpg`](05-gpg.md) | OpenPGP encrypt, decrypt, sign, and verify — keys, armored files, and signed checksum workflows. |
| [`age`](06-age.md) | Simple modern file encryption — native or SSH recipients, armor, passphrase, tar pipes. |
| [io_uring and seccomp](07-io-uring-seccomp.md) | io_uring and seccomp: filters per opcode |
| [`setpriv --landlock-*`](08-landlock-setpriv.md) | Unprivileged Landlock sandbox: filesystem allow-lists from the command line; TCP via the Landlock syscalls (ABI 4+). |
| [unprivileged user namespaces](09-unprivileged-user-namespaces.md) | Unprivileged User Namespaces: What "root" Inside One Can Reach |
| [OpenSSH on musl](10-openssh-musl-sshole.md) | OpenSSH on musl (sshole): detect, mitigate, upgrade |
| [`aa-status`](11-aa-status.md) | Reports AppArmor status and loaded enforce/complain profiles on Debian, Ubuntu, and openSUSE. |
| [`fail2ban-client`](12-fail2ban-client.md) | Inspects Fail2ban jails and bans/unbans offending IPs for SSH and web services. |

## Suggested starting points

1. MAC Mode: `getenforce` / `setenforce` (SELinux) or `aa-status` (AppArmor).
2. Labels after copy/mv: `restorecon`.
3. Selective privilege on binaries: `getcap` / `setcap`.
4. Automated brute-force defense: `fail2ban-client status sshd`.
5. Download authenticity: `gpg --verify` on signed `SHA256SUMS`, then `sha256sum -c`.
6. Encrypt a backup tarball: `age-keygen`, then `tar … \| age -r …`.
7. Unprivileged filesystem sandbox: `setpriv --landlock-access fs` plus `path-beneath` rules (see the Landlock chapter).

## Related parts

- Users and groups — `sudo` and accounts
- Files and paths — DAC permissions, ACLs, and `sha256sum`
- Networking — host firewalls; `openssl` for TLS cert triage

Continue with the individual command pages in this part.
