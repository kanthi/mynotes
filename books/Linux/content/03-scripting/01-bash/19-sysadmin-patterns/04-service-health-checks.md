---
title: Service Health Checks with Retries
---

# Service Health Checks with Retries

Exponential backoff health check loop:

```bash
wait_for_service() {
    local url="$1"
    local retries=5
    local wait_sec=2
    until curl -sSf "$url" >/dev/null || [ $retries -eq 0 ]; do
        echo "Service unavailable, retrying in ${wait_sec}s..."
        sleep "$wait_sec"
        (( retries-- ))
        (( wait_sec *= 2 ))
    done
}
```

## Bash automation for operational tasks

For administrative scripts, favor small functions with explicit inputs and outputs, quote expansions, check dependencies, and send diagnostics to stderr. Use `set -euo pipefail` only with an understanding of its edge cases, especially commands used as conditional tests and pipelines. Make destructive steps opt-in, add timeouts around network calls, and ensure retries are bounded. Scripts that touch networking or service configuration should validate the target distribution and configuration syntax before restarting a service; a command succeeding does not mean the host remains reachable. The source clipping was an undated overview without a stable original URL.
