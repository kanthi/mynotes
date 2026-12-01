---
title: 'Chapter 25: Scripting Parameters'
---

# Chapter 25: Scripting Parameters

Production scripts accept options, positional arguments, and interactive input cleanly using Bash's special positional variables, `shift`, `read`, `getopts`, and `shopt`.

## Positional Parameters and `shift`

| Variable | Meaning |
|----------|---------|
| `$0` | Script name as invoked |
| `$1`, `$2`, ... `${10}` | Positional arguments (braces required for 10+) |
| `$#` | Number of positional arguments |
| `"$@"` | All arguments as **separate quoted words** (almost always what you want!) |
| `"$*"` | All arguments joined into a single string |

`shift` discards `$1` and shifts `$2 -> $1`, `$3 -> $2`, decrementing `$#`.

## Parsing Flags with `getopts` and Reading User Input (`read`)

```bash
#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

verbose=0
out_file=""

while getopts ":vo:h" opt; do
    case "$opt" in
        v) verbose=1 ;;
        o) out_file="$OPTARG" ;;
        h) echo "Usage: $0 [-v] [-o file] [args...]"; exit 0 ;;
        :) echo "Option -$OPTARG requires an argument" >&2; exit 2 ;;
        \?) echo "Unknown option: -$OPTARG" >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))

(( verbose )) && echo "Remaining positional args ($#): $*" >&2

# Interactive prompt with timeout (-t) and raw mode (-r)
if [[ -z "$out_file" ]]; then
    read -r -t 10 -p "Enter output filename [default.txt]: " out_file || true
    out_file="${out_file:-default.txt}"
fi
echo "Selected output: $out_file"
```

Use `read -rs -p "Password: " secret` (`-s` silent) whenever prompting for passwords so keystrokes are not echoed to the terminal.
