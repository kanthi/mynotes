---
title: 'Chapter 18: I/O Redirection'
---

# Chapter 18: I/O Redirection

Every Linux process inherits three standard file descriptors: **`0` (`stdin`)**, **`1` (`stdout`)**, and **`2` (`stderr`)**. I/O redirection rewires those descriptors to files, pipes, or `/dev/null` before the command executes.

## Redirection Operators Reference

| Syntax | Effect |
|--------|--------|
| `cmd > file` | Redirect `stdout` (FD 1) to `file`, **truncating** existing contents |
| `cmd >> file` | Redirect `stdout` to `file`, **appending** to the end |
| `cmd 2> err.log` | Redirect `stderr` (FD 2) to `err.log` |
| `cmd > out.log 2>&1` | Redirect **both** `stdout` and `stderr` to `out.log` (order matters!) |
| `cmd &> out.log` | Bash shorthand for `> out.log 2>&1` |
| `cmd < input.txt` | Feed `input.txt` into `stdin` (FD 0) |
| `cmd 2>/dev/null` | Discard error messages silently |
| `cmd << 'EOF'` | **Here-document:** feed multi-line literal text (quoting `'EOF'` disables variable expansion!) |
| `cmd <<< "text"` | **Here-string:** feed a single string directly into `stdin` |

### Why Order Matters in `> file 2>&1`

Bash evaluates redirections **left to right**:
- `cmd > all.log 2>&1` first points FD 1 to `all.log`, then copies FD 1's destination to FD 2 -> **both go to `all.log`**.
- `cmd 2>&1 > all.log` points FD 2 to the terminal (FD 1's *old* destination), then points FD 1 to `all.log` -> errors still go to the terminal!

### Here-Document Example (Writing Config Files Safely)

```bash
# Single-quoted 'EOF' prevents $variables from expanding prematurely
cat << 'EOF' > /tmp/sample.conf
# Generated configuration
user = $USER_LITERAL
timeout = 30
EOF

# Here-string for quick single-line input to filters
wc -w <<< "one two three four"
```
