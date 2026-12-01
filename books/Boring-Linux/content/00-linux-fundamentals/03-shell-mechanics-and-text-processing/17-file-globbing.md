---
title: 'Chapter 17: File Globbing'
---

# Chapter 17: File Globbing

**File globbing** (pathname expansion) is performed by **Bash before the command runs**—the command itself never sees `*` or `?`, only the sorted list of matching filenames. Globbing is **not** regular expressions!

## Wildcard Patterns

| Pattern | Matches | Example |
|---------|---------|---------|
| `*` | Zero or more characters (excludes leading `.` dotfiles by default) | `*.log`, `backup-*.tar.gz` |
| `?` | Exactly **one** character | `host-?.conf` |
| `[abc]` | Any one character in the set | `file[123].txt` |
| `[!abc]` or `[^abc]` | Any one character **not** in the set | `[!0-9]*.sh` |
| `[[:digit:]]`, `[[:alpha:]]` | POSIX character classes (locale-safe!) | `log-[[:digit:]][[:digit:]].txt` |

## The `$LANG` / Locale Trap with `[a-z]`

In many UTF-8 locales (`LANG=en_US.UTF-8`), character ranges collate in dictionary order (`aAbBcC...zZ`), so `[a-z]` **accidentally matches uppercase letters** `A`–`Y`!

Avoid locale surprises by using **POSIX character classes** or forcing `LC_COLLATE=C`:

```bash
# Locale-safe: matches ONLY lowercase ASCII/locale letters
ls [[:lower:]]*.txt

# Or force byte-order (ASCII) collation explicitly
LC_ALL=C ls [a-z]*.txt
```

## Handy Bash Globbing Options (`shopt`)

```bash
shopt -s nullglob   # Unmatched glob expands to nothing instead of literal "*.foo"
shopt -s globstar   # Enables recursive "**" matching (e.g., ls **/*.conf)
shopt -s extglob    # Enables extended globs like !(*.bak) ("everything except .bak")
```
