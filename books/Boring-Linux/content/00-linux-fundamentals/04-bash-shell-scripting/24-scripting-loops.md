---
title: 'Chapter 24: Scripting Loops'
---

# Chapter 24: Scripting Loops

Conditionals (`if`/`elif`/`else`) and loops (`for`, `while`, `until`) turn static command lists into adaptive automation scripts.

## Conditional Tests: `[ ]` vs. `[[ ]]`

- **`[ ... ]`** is the POSIX `test` builtin (requires spaces around brackets and careful quoting of `"$var"`).
- **`[[ ... ]]`** is Bash's safer extended test keyword: no word-splitting on variables, supports `&&`/`||` inside the test, glob matching (`== *.log`), and regex matching (`=~`).

| Test | Meaning |
|------|---------|
| `-e "$p"` / `-f "$p"` / `-d "$p"` | Path exists / is regular file / is directory |
| `-r "$p"` / `-w "$p"` / `-x "$p"` | Readable / writable / executable |
| `-z "$s"` / `-n "$s"` | String is empty / non-empty |
| `"$a" == "$b"` / `"$a" != "$b"` | String equality / inequality |
| `-eq`, `-ne`, `-lt`, `-le`, `-gt`, `-ge` | Integer numeric comparisons |

```bash
#!/usr/bin/env bash
set -euo pipefail

target="${1:-/etc/hosts}"
if [[ -f "$target" ]]; then
    echo "$target is a regular file"
elif [[ -d "$target" ]]; then
    echo "$target is a directory"
else
    echo "$target does not exist" >&2
    exit 1
fi
```

## Iteration: `for`, `while`, and `until`

```bash
# 1. Iterate over globbed files safely (never parse `ls`!)
for conf in /etc/systemd/system/*.service; do
    [[ -e "$conf" ]] || continue
    echo "Unit: $conf"
done

# 2. Read a file line-by-line preserving spaces and backslashes
while IFS= read -r line; do
    [[ -z "$line" || "$line" == \#* ]] && continue
    echo "Config: $line"
done < /etc/hosts

# 3. Retry until a condition succeeds (with bounded attempts)
attempt=0
until ping -c1 -W1 localhost >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    (( attempt >= 5 )) && { echo "Timed out" >&2; exit 1; }
    sleep 1
done
```
