---
title: Using Builtins Over External Tools
---

# Using Builtins Over External Tools

The Bash prefix operators remove different amounts of text. The difference appears as soon as a path has more than one slash.

```bash
for path in main.c src/main.c src/lib/main.c src/lib/; do
    printf 'path=<%s> short=<%s> long=<%s> basename=<%s>\n' \
        "$path" "${path#*/}" "${path##*/}" "$(basename "$path")"
done
```

| Input | Shortest match removed | Longest match removed | `basename` |
| --- | --- | --- | --- |
| `main.c` | `main.c` | `main.c` | `main.c` |
| `src/main.c` | `main.c` | `main.c` | `main.c` |
| `src/lib/main.c` | `lib/main.c` | `main.c` | `main.c` |
| `src/lib/` | `lib/` | empty | `lib` |

Use `${path#*/}` to remove one leading component from these relative paths. Use `${path##*/}` when you need the last component and know there is no trailing slash. If directory operands with trailing slashes are valid, keep `basename` or explicitly define how to normalize them.

## Check what the shell will run

Run `type -a printf` to see which implementations Bash can find. A builtin avoids starting a separate executable when called directly. Placing it in a command substitution or pipeline can still create a subshell. Use `printf -v label 'job-%04d' 7` to assign `job-0007` directly to a variable.
