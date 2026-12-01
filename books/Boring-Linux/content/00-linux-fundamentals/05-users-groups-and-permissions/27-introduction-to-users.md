---
title: 'Chapter 27: Introduction to Users'
---

# Chapter 27: Introduction to Users

Linux is a multi-user operating system from the kernel up: every process and every file carries a numeric **User ID (UID)** and **Group ID (GID)**. UID `0` (`root`) bypasses normal DAC permission checks; regular human users typically start at UID `1000`, and system service accounts occupy UIDs `1`–`999`.

## Inspecting Sessions and Identity

```bash
whoami          # Effective username of current shell
id              # Real/effective UID, primary GID, and all supplementary groups
who             # Currently logged-in users and their terminals/IPs
w               # Logged-in users + uptime, load average, and running command
last -n 10      # Recent login history from /var/log/wtmp
```

## Switching Privileges: `su` vs. `sudo` and `visudo`

- **`su - <user>`:** Switches to another user using the **target user's password** (always include `-` to load a clean login environment and `$PATH`).
- **`sudo <cmd>`:** Runs a command as `root` (or `-u <user>`) using **your own password**, audited to the systemd journal / `/var/log/auth.log`, governed by `/etc/sudoers` and `/etc/sudoers.d/*`.
- **`sudo -i`:** Starts an interactive root login shell.
- **`sudo visudo` / `sudo visudo -f /etc/sudoers.d/ops`:** **Always** edit sudoers via `visudo`—it validates syntax before saving so a typo never locks you out of `sudo`!

```text
# /etc/sudoers.d/ops — Allow ops group to restart only nginx without a password
%ops ALL=(root) NOPASSWD: /usr/bin/systemctl restart nginx
```
