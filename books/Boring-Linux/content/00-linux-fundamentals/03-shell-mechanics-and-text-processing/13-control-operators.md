---
title: 'Chapter 13: Control Operators'
---

# Chapter 13: Control Operators

Shell control operators let you chain commands sequentially, branch based on exit status (`$?`), run jobs in the background, and escape special characters without writing a full script.

## Exit Status (`$?`)

Every command exits with an integer code from `0` to `255`:
- **`0`** = success (true in shell conditionals).
- **Non-zero (`1`–`255`)** = failure (false).

Inspect the immediately preceding command's exit status with `echo $?`.

## Essential Control Operators

| Operator | Behavior | Example |
|----------|----------|---------|
| `;` | Run second command unconditionally after first finishes | `date; uptime` |
| `&&` | **AND:** Run second command **only if** first exited `0` | `mkdir build && cd build` |
| `\|\|` | **OR:** Run second command **only if** first exited **non-zero** | `grep -q root /etc/passwd \|\| echo "missing"` |
| `&` | Run command asynchronously in the **background** | `sleep 30 &` (inspect with `jobs`, bring back with `fg`) |
| `\` | Escape the next single character (or continue a long line across newline) | `echo \$HOME`, `echo "a b" \` |

### Beware `&&` + `||` Precedence

In Bash, `A && B || C` is **not** identical to `if A; then B; else C; fi`: if `A` succeeds (`0`) and `B` *fails* (non-zero), `C` will also execute! Use a proper `if/then/else` block whenever `B` can fail.

```bash
# Safe multi-line command with backslash continuation
tar -czf backup.tar.gz \
    /etc/ssh \
    /etc/systemd/system \
    && echo "Backup succeeded"
```
