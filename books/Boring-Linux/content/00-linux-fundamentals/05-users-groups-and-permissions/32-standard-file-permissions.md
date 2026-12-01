---
title: 'Chapter 32: Standard File Permissions'
---

# Chapter 32: Standard File Permissions

Every Linux file and directory has an **owner (user `u`)**, a **group (`g`)**, and **others (`o`)**, each with three permission bits: **read (`r=4`)**, **write (`w=2`)**, and **execute (`x=1`)**.

## Meaning of `rwx` on Files vs. Directories

| Bit | Value | On a Regular File | On a Directory |
|-----|-------|-------------------|----------------|
| `r` | `4` | Read file contents | List filenames inside (`ls`) |
| `w` | `2` | Modify file contents | Create, rename, or **delete** files inside (requires `x` too!) |
| `x` | `1` | Execute as a program/script | Traverse (`cd`) and access files inside by name |

## Ownership (`chown`, `chgrp`), `chmod`, and `umask`

```bash
sudo chown alice:platform app.conf   # Set owner and group together
sudo chgrp -R platform /srv/project  # Recursively change group

# Octal vs. symbolic chmod
chmod 640 secrets.env                # rw-r----- (owner rw, group r, others none)
chmod 755 deploy.sh                  # rwxr-xr-x
chmod g+w,o-rwx shared.txt           # Symbolic adjustment
chmod -R u=rwX,g=rX,o= /srv/project  # Capital X: sets +x ONLY on directories & already-executable files!
```

### Default Creation Permissions (`umask`)

`umask` **subtracts** bits from base creation modes (`666` for files, `777` for directories):
- `umask 0022` (common root/server default) -> new files `644`, new dirs `755`.
- `umask 0002` (user-private-group default) -> new files `664`, new dirs `775`.
- `umask 0077` (strict private) -> new files `600`, new dirs `700`.
