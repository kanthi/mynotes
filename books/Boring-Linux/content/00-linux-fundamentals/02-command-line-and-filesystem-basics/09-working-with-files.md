---
title: 'Chapter 9: Working with Files'
---

# Chapter 9: Working with Files

Linux filesystems are **case-sensitive** (`Report.txt` and `report.txt` are two completely different files), file extensions are purely conventions (not enforced by the kernel), and nearly every OS object—regular files, directories, disks, sockets, pipes—is accessed through the unified file namespace.

## Inspecting Real File Types with `file`

Because extensions like `.txt` or `.bin` can lie, use `file` to inspect a file's magic header bytes:

```bash
file /bin/ls /etc/passwd /dev/null /tmp
```

## Creating, Copying, Moving, Renaming, and Deleting

```bash
touch notes.txt              # Create empty file, or update mtime if it exists
cp notes.txt notes.bak       # Copy file
cp -a src_dir/ dst_dir/      # Archive copy: recursive + preserves perms, timestamps, symlinks
mv notes.txt archive/        # Move into directory
mv old_name.txt new_name.txt # Rename in place (atomic on same filesystem!)

rm -i notes.bak              # Prompt before deleting
rm -rf ./build_tmp           # Recursively force-delete (NO trash bin — verify path first!)
```

### Batch Renaming with `rename`

On Debian/Ubuntu, Perl-based `rename` (install `rename` package) applies regex substitutions across many files, with `-n` for a safe dry-run first:

```bash
# Dry-run: preview replacing spaces with underscores in all .txt files
rename -n 's/ /_/g' *.txt

# Apply for real once preview looks right
rename 's/ /_/g' *.txt
```

(On RHEL/CentOS Stream, `rename` comes from `util-linux` with syntax `rename old new files...`, e.g., `rename .htm .html *.htm`.)
