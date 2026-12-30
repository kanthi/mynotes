---
title: Minimizing Subshells and Efficient I/O
---

# Minimizing Subshells and Efficient I/O

A loop may need to update state that the parent shell reads later. Redirect input into the loop to keep its counter in the current shell. In a typical Bash pipeline the last command runs in a subshell, so its variable changes can disappear.

## Count records without losing the final one

```bash
file=$(mktemp) || exit 1
printf '  first  \n\nlast' > "$file"
count=0
while IFS= read -r line || [[ -n "$line" ]]; do
    ((count += 1))
    printf '%d <%s>\n' "$count" "$line"
done < "$file"
printf 'records=%d\n' "$count"
rm -f -- "$file"
```

Expect three records. The spaces in the first remain visible inside the angle brackets. The second is empty. The third has no terminating newline. In that last read Bash assigns `last` but returns failure at end of file, so the extra test keeps the partial record. On the following read the variable is empty and the loop ends.

Remove the extra test and the count becomes two. Restore it and try a file ending with a newline. The loop does not invent a fourth record. For large inputs where the only goal is counting records, compare the loop with a single `awk 'END {print NR}'` invocation.
