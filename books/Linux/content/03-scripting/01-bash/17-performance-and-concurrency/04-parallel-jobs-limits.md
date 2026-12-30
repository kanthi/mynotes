---
title: Parallel Execution with Background Jobs and Limits
---

# Parallel Execution with Background Jobs and Limits

A background command can fail while the parent script continues. Waiting without recording each exit status can make a failed batch look successful. Use a small local job to test both the concurrency limit and the final status before substituting real work.

## Bound the batch and keep each status

Save as `batch.sh` and run with Bash. This example uses explicit process IDs, so it also works on versions without `wait -n`.

```bash
limit=3
failed=0
pids=()

run_one() {
    printf 'starting %s\n' "$1"
    [[ "$1" != broken ]]
}

drain_batch() {
    local pid status
    for pid in "${pids[@]}"; do
        if wait "$pid"; then
            continue
        else
            status=$?
            printf 'pid %s exited %s\n' "$pid" "$status" >&2
            failed=1
        fi
    done
    pids=()
}

for name in "$@"; do
    run_one "$name" &
    pids+=("$!")
    if (( ${#pids[@]} == limit )); then
        drain_batch
    fi
done
drain_batch
exit "$failed"
```

## Verify a partial final batch

```bash
bash batch.sh one two three four
echo "$?"
bash batch.sh one two three broken || echo "failure propagated"
```

The first invocation returns zero. The second prints a nonzero child status and the failure message. Removing the last `drain_batch` would miss the fourth job. Moving `broken` to the first batch checks that later successes cannot erase a failure.

This is a batch limit. A slow first group delays the next group even if other slots have become free. For uneven jobs a rolling pool can improve utilization, but it must still account for every completion.
