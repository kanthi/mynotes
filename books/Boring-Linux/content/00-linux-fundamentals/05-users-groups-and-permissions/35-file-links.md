---
title: 'Chapter 35: File Links'
---

# Chapter 35: File Links

On Linux filesystems, a filename does **not** live inside the file itself. A directory is simply a table mapping **filenames (dentries)** to numeric **inodes**, and the inode stores the metadata (permissions, owner, timestamps, link count) and pointers to the data blocks on disk.

![Inodes, Hard Links, and Symbolic Links](../../../images/diagram-linux-permissions-inodes.svg)

## Hard Links vs. Symbolic Links (`ln`)

| Property | Hard Link (`ln src dst`) | Symbolic Link (`ln -s src dst`) |
|----------|--------------------------|----------------------------------|
| Inode number (`ls -li`) | **Identical** to target | Own separate inode (`l` file type) |
| Link count on target | Increments by 1 | Unchanged |
| Crosses filesystems? | No | **Yes** |
| Can link directories? | No | **Yes** |
| If original is deleted | Data survives until link count reaches `0` (and no open FDs remain) | Becomes a **dangling (broken) symlink** |

## Practical Commands

```bash
echo "hello inode" > orig.txt
ln orig.txt hard.txt            # Hard link (same inode)
ln -s orig.txt sym.txt          # Symbolic link (new inode pointing to "orig.txt")

ls -li orig.txt hard.txt sym.txt
stat orig.txt                   # Inspect exact Inode, Links count, and Blocks

readlink -f sym.txt             # Resolve canonical target path

# Atomic symlink swap (zero-downtime release switching!):
ln -sfn /srv/releases/v2 /srv/current
```
