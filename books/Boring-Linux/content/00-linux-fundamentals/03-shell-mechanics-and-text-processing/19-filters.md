---
title: 'Chapter 19: Filters'
---

# Chapter 19: Filters

A **filter** reads text from `stdin`, transforms or selects lines, and writes the result to `stdout`. Connecting filters with pipes (`|`) lets you analyze gigabytes of logs and CSVs in one line without writing a custom program.

## Essential UNIX Filter Toolkit

| Filter | Purpose | Common Idiom |
|--------|---------|--------------|
| `cat` | Concatenate streams | `cat a.log b.log` |
| `tee` | Split stream to **both** a file and `stdout` | `cmd \| tee -a build.log` |
| `grep` | Select lines matching a pattern | `grep -iE 'err\|warn' app.log` |
| `cut` | Extract columns by delimiter or byte range | `cut -d: -f1,7 /etc/passwd` |
| `tr` | Translate, squeeze, or delete characters | `tr '[:lower:]' '[:upper:]'`, `tr -s ' '` |
| `wc` | Count lines (`-l`), words (`-w`), bytes (`-c`) | `wc -l /etc/passwd` |
| `sort` | Sort lines (`-n` numeric, `-r` reverse, `-k2` key) | `sort -t: -k3,3n /etc/passwd` |
| `uniq` | Collapse **adjacent** duplicates (always `sort` first!) | `sort names.txt \| uniq -c \| sort -rn` |
| `comm` | Compare two **sorted** files (col 1: left-only, col 2: right-only, col 3: common) | `comm -23 <(sort a) <(sort b)` |
| `od` | Octal / hex dump of raw bytes | `od -tx1 -tc file.bin \| head` |
| `sed` | Stream editor for substitution and line selection | `sed -E 's/[0-9]+/NUM/g' log.txt` |

## Composing a Real Pipeline

Count the top 5 shells used in `/etc/passwd` and simultaneously save the full breakdown to a file:

```bash
cut -d: -f7 /etc/passwd \
  | sort \
  | uniq -c \
  | sort -rn \
  | tee /tmp/shell-counts.txt \
  | head -n 5
```
