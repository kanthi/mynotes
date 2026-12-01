---
title: 'Chapter 28: User Management'
---

# Chapter 28: User Management

Local user metadata lives in the world-readable colon-delimited file `/etc/passwd`. Managing accounts cleanly with `useradd`, `usermod`, `userdel`, and `/etc/skel/` keeps home directories, shells, and UIDs consistent across your fleet.

## Anatomy of `/etc/passwd`

```text
alice:x:1001:1001:Alice Dev:/home/alice:/bin/bash
```

The seven fields are: `username : password_placeholder (x -> /etc/shadow) : UID : primary GID : GECOS comment : home_dir : login_shell`.

## Account Lifecycle Commands

```bash
# Create a user with home directory (-m), bash shell (-s), and supplementary group (-G)
sudo useradd -m -s /bin/bash -G sudo,docker -c "Alice Dev" alice

# Create a non-login system service account (no home, nologin shell)
sudo useradd --system --no-create-home --shell /usr/sbin/nologin appworker

# Add a user to an extra group (ALWAYS include -a with -G, or existing groups are replaced!)
sudo usermod -aG www-data alice

# Change a user's login shell
sudo chsh -s /bin/zsh alice

# Lock an account without deleting files
sudo usermod -L alice

# Delete account and its home directory (-r)
sudo userdel -r alice
```

## Default Home Directory Template: `/etc/skel/`

Whenever `useradd -m` creates a new home directory, it copies every file and dotfile from `/etc/skel/` (such as `.bashrc`, `.profile`, `.bash_logout`) into `/home/<user>` and sets ownership to the new user. Customize `/etc/skel/` to standardize prompts, aliases, or `.vimrc` for every future account.
