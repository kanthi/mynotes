---
title: 'Chapter 31: Groups'
---

# Chapter 31: Groups

Linux uses **groups** to grant shared file and device access to teams of users without sharing passwords. Every user has one **primary group** (stored in `/etc/passwd`) and zero or more **supplementary groups** (stored in `/etc/group`).

## Anatomy of `/etc/group`

```text
devops:x:1050:alice,bob
```

Fields: `group_name : password_placeholder : GID : comma_separated_members`.

## Group Management Commands

```bash
sudo groupadd devops                # Create new group
sudo groupmod -n platform devops    # Rename group
sudo gpasswd -a alice platform      # Add user to group
sudo gpasswd -d bob platform        # Remove user from group
sudo groupdel platform              # Delete group (must not be any user's primary group)
sudo vigr                           # Safely edit /etc/group with file locking

groups alice                        # Show all groups for alice
newgrp platform                     # Switch active primary group in current shell without re-login
```
