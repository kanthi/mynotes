# Fork Costs and Eliminating Subshells in Hot Loops

When a loop starts a process for each input line, startup cost can dominate the useful work. Compare a pipeline per record with a shell expansion or a single tool processing the entire file. Check that all versions handle the same inputs before timing them.

![Cost comparison of spawning external fork+exec processes inside a shell loop versus builtins and single awk pass](../../../../images/diagram-linux-shell-fork-cost.svg)

## Built-In Parameter Expansion vs. External Commands

| Task | External command | Bash expression | Input assumption |
| --- | --- | --- | --- |
| Strip a suffix | `basename "$f" .log` | `${f%.log}` | A simple filename longer than the suffix |
| Extract filename | `basename "$path"` | `${path##*/}` | Nonempty path without a trailing slash |
| Extract directory | `dirname "$path"` | `${path%/*}` | A simple path such as `src/main.c` |
| Lowercase ASCII | `tr A-Z a-z` | `${s,,}` | Bash 4 or newer in the C locale |
| Count bytes | `printf %s "$s" \| wc -c` | `${#s}` | Use the C locale for byte counting |

Try `path=main.c`. The suffix pattern finds no slash, so the result stays `main.c`. The directory utility returns `.`. See [the builtin comparison](02-builtins-vs-externals.md) for more boundary cases.

## Hands-On Lab: Benchmark Parameter Expansion vs. Subshell `cut`

Run this 500-iteration local benchmark to feel the latency difference firsthand:

```bash
# Slow: spawns external `cut` process 500 times
time for ((i=1; i<=500; i++)); do
  result=$(printf 'user:%s:admin\n' "$i" | cut -d: -f2)
done

# Fast: zero forks using pure parameter expansion
time for ((i=1; i<=500; i++)); do
  line="user:${i}:admin"
  tmp="${line#*:}"
  result="${tmp%%:*}"
done
```
