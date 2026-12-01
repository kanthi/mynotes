---
title: 'Chapter 21: Regular Expressions'
---

# Chapter 21: Regular Expressions

Regular expressions (**regex**) are a mini-language for matching text patterns inside tools like `grep`, `sed`, `awk`, and `rename`. Always wrap regex patterns in **single quotes** (`'...'`) so Bash does not expand `*`, `?`, or `$` before the tool sees them.

## BRE vs. ERE vs. PCRE

| Dialect | Flag in `grep` / `sed` | Special Quantifiers & Grouping |
|---------|------------------------|--------------------------------|
| **BRE** (Basic Regular Expressions) | Default `grep`, default `sed` | `\+`, `\?`, `\|`, `\( ... \)`, `\{n,m\}` require backslashes |
| **ERE** (Extended Regular Expressions) | `grep -E`, `sed -E` | `+`, `?`, `\|`, `( ... )`, `{n,m}` work **without** backslashes (recommended default!) |
| **PCRE** (Perl-Compatible) | `grep -P`, Perl `rename` | Adds `\d`, `\s`, non-greedy `.*?`, lookahead `(?=...)` / lookbehind `(?<=...)` |

## Core Regex Building Blocks (ERE)

| Token | Matches |
|-------|---------|
| `.` | Any single character (except newline) |
| `^` / `$` | Start / end of line |
| `[0-9]`, `[^0-9]` | Any digit / any non-digit |
| `*`, `+`, `?` | 0 or more, 1 or more, 0 or 1 of previous atom |
| `{n,m}` | Between `n` and `m` repetitions |
| `(foo\|bar)` | Alternation + capture group (`\1` backreference in `sed`) |
| `\<word\>` or `\bword\b` | Whole-word boundary |

## Practical Examples in `grep`, `sed`, and `rename`

```bash
# ERE: match non-comment, non-blank config lines
grep -Ev '^\s*(#|$)' /etc/ssh/sshd_config

# PCRE: extract only IPv4-shaped tokens from a log file
grep -oP '\b(?:\d{1,3}\.){3}\d{1,3}\b' /var/log/auth.log | sort -u

# sed ERE: swap "Last, First" into "First Last" using capture groups \1 and \2
echo "Torvalds, Linus" | sed -E 's/^([^,]+), (.+)$/\2 \1/'

# Perl rename: lowercase all .JPG extensions safely (-n dry-run first)
rename -n 's/\.JPG$/.jpg/' *.JPG
```
