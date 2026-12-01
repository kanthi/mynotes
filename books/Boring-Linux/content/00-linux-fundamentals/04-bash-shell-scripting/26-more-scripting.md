---
title: 'Chapter 26: More Scripting'
---

# Chapter 26: More Scripting

Modular Bash scripts combine integer arithmetic (`(( ... ))`), multi-way branching (`case`), reusable functions with `local` variables, and strict discipline around `eval`.

## Integer Arithmetic: `(( ... ))` and `$(( ... ))`

Prefer `(( ... ))` (statement/test) and `$(( ... ))` (expansion) over legacy `let` or `expr`:

```bash
count=5
(( count += 3 ))               # Modifies `count` -> 8
double=$(( count * 2 ))        # Expands to 16
if (( double > 10 && count == 8 )); then
    echo "double=$double"
fi
```

(Remember Bash arithmetic is integer-only; use `awk` or `bc` for floating-point math.)

## `case` Branching and Functions with `local` Variables

Always declare function variables with **`local`** so they do not pollute the caller's global scope, and remember `return` sets an integer exit code (`0`–`255`) while `echo` returns string output:

```bash
#!/usr/bin/env bash
set -euo pipefail

service_action() {
    local action="${1:?missing action}"
    local svc="${2:?missing service}"

    case "$action" in
        start|stop|restart|reload)
            echo "Would run: systemctl $action $svc"
            return 0
            ;;
        status)
            systemctl is-active "$svc" || true
            return 0
            ;;
        *)
            echo "Unsupported action: $action" >&2
            return 2
            ;;
    esac
}

service_action restart nginx
```

## Why `eval` Is Almost Always a Bug

`eval` parses and executes a string a **second time** as shell code. If any part of that string comes from a filename, user argument, or network response, `eval` becomes an instant **arbitrary command injection** vulnerability. Replace `eval` with Bash arrays (`cmd=(grep -E "$pat" "$file"); "${cmd[@]}"`) or namerefs (`local -n ref="$1"`).
