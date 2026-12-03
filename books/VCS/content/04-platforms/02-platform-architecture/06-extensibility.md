---
title: Extensibility
---

# Extensibility

Git platforms sit at the center of software delivery, connecting issue trackers, CI/CD runners, artifact registries, security scanners, and chatops bots. To support these integrations without baking every third-party tool into the core binary, platforms expose five extension boundaries: synchronous server-side hooks, asynchronous webhooks, APIs (REST/GraphQL), installable apps/bots, and in-process plugins.

## Synchronous Hooks vs. Asynchronous Webhooks

Choosing between a synchronous hook and an asynchronous webhook is a choice between **consistency** and **availability**.

| Mechanism | Execution Timing | Blocks `git push`? | Typical Use Case | Blast Radius on Failure |
| :--- | :--- | :--- | :--- | :--- |
| `pre-receive` / `update` hook | Before refs advance | Yes | Secret scanning, commit message/signature policy, branch locks | Outage blocks all pushes to affected repos |
| `post-receive` hook | Immediately after refs advance | Partially (client waits for hook exit) | Triggering internal cache invalidation or lightweight notifications | Slow hook delays developer terminal return |
| Webhook (HTTP POST) | Asynchronous queue worker | No | CI triggers, Slack/Teams alerts, issue sync, external mirrors | Delayed delivery; push still succeeds |

> [!WARNING]
> Never call external network services (Jira, Slack, external vulnerability scanners) synchronously inside a `pre-receive` hook. If the external API stalls or experiences a 30-second timeout, every developer `git push` hangs and SSH/HTTP worker pools exhaust.

## Webhook Architecture and Reliability

A production webhook subsystem treats event emission as a durable message-delivery problem:

1. **Event capture**: A state change (push, merge request opened, pipeline finished) writes an event payload to a background job queue inside the same transaction or immediately after commit.
2. **Payload signing**: The worker computes an HMAC-SHA256 digest of the raw request body using a per-webhook shared secret and attaches it in a header (e.g., `X-Hub-Signature-256: sha256=<hex>`).
3. **Delivery with bounded timeouts**: The HTTP client enforces strict connect (e.g., 2 s) and read (e.g., 10 s) timeouts, plus `X-Delivery-ID` UUID headers so receivers can deduplicate retries.
4. **Backoff and circuit breaking**: Failed deliveries (non-2xx or timeout) retry with exponential backoff and jitter. Repeated failures trip a per-endpoint circuit breaker so one dead customer URL cannot starve the shared worker pool.

### Security Risks in Webhook Egress

Because users configure arbitrary webhook URLs, the platform's webhook worker becomes an open HTTP client inside your infrastructure. Without controls, an attacker can register `http://169.254.169.254/latest/meta-data/` or `http://10.0.0.5:5432/` to probe internal services (Server-Side Request Forgery, SSRF). Production platforms mitigate this by:

- Resolving DNS and blocking RFC 1918, loopback, link-local, and cloud metadata IP ranges immediately before connecting (preventing DNS rebinding).
- Routing outbound webhooks through a dedicated egress proxy isolated in a DMZ network.

## Runnable Example: Verifying Signed Webhooks and Enforcing `pre-receive` Policy

### 1. Constant-Time HMAC Webhook Receiver (Python)

This standalone receiver validates `X-Hub-Signature-256` using `hmac.compare_digest` (preventing timing side-channel attacks) and tracks delivery IDs for idempotency:

```python
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

WEBHOOK_SECRET = b"replace-with-32-byte-secret"
SEEN_DELIVERIES: set[str] = set()


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        sig_header = self.headers.get("X-Hub-Signature-256", "")
        delivery_id = self.headers.get("X-Delivery-ID", "")

        expected = "sha256=" + hmac.new(WEBHOOK_SECRET, body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig_header, expected):
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"invalid signature\n")
            return

        if delivery_id and delivery_id in SEEN_DELIVERIES:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"duplicate delivery ignored\n")
            return

        if delivery_id:
            SEEN_DELIVERIES.add(delivery_id)

        payload = json.loads(body.decode("utf-8"))
        print(f"Accepted event ref={payload.get('ref')} delivery={delivery_id}")
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b"accepted\n")


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8080), WebhookHandler).serve_forever()
```

### 2. Bounded `pre-receive` Policy Hook

Server-side `pre-receive` hooks read `<old-oid> <new-oid> <refname>` lines from `stdin`. Keep them fast, local, and deterministic:

```bash
#!/usr/bin/env bash
set -euo pipefail

ZERO_OID="0000000000000000000000000000000000000000"

while read -r old_oid new_oid refname; do
  # Block deletion of the default branch
  if [[ "$refname" == "refs/heads/main" && "$new_oid" == "$ZERO_OID" ]]; then
    echo "ERROR: deleting refs/heads/main is prohibited." >&2
    exit 1
  fi

  # Skip branch deletions for commit inspection
  if [[ "$new_oid" == "$ZERO_OID" ]]; then
    continue
  fi

  # Reject commits introducing files larger than 10 MiB
  while read -r _type _obj size path; do
    if (( size > 10485760 )); then
      echo "ERROR: $path ($size bytes) exceeds 10 MiB limit; use Git LFS." >&2
      exit 1
    fi
  done < <(git rev-list --objects "$old_oid..$new_oid" \
    | git cat-file --batch-check='%(objecttype) %(objectname) %(objectsize) %(rest)' \
    | awk '$1 == "blob" { print $1, $2, $3, $4 }')
done
```

Notice that on a new branch push, `old_oid` is `$ZERO_OID`, so production hooks replace `$old_oid..$new_oid` with `git rev-list "$new_oid" --not --all` to avoid scanning the entire history.

## APIs, Apps, and In-Process Plugins

- **REST and GraphQL APIs**: REST handles simple CRUD and file/archive downloads; GraphQL reduces round-trips when fetching nested PR metadata (reviewers, checks, comments) in one query. Production APIs enforce token-bucket rate limits and GraphQL query-complexity budgets to stop expensive `nodes(first: 100)` fan-outs.
- **Apps / Bot Principals**: Modern platforms (GitHub Apps, GitLab Service Accounts) decouple automation from human user accounts. Apps authenticate via short-lived installation tokens, declare least-privilege permissions, and continue working when employees leave.
- **In-process plugins**: Platforms like Gerrit and Bitbucket Data Center allow JVM plugins to run inside the server process. While this enables deep UI and hook customization with zero IPC overhead, a memory leak or uncaught exception in a third-party plugin crashes the entire Git server and complicates major version upgrades.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Webhook storm on tag/branch sync | Pushing 1,000 tags emits 1,000 individual HTTP requests | Coalesce bulk ref updates or cap per-repo queue concurrency with rate limits |
| Internal network probing via webhooks | Unvalidated user-supplied webhook URLs resolve to private IPs | Block private/metadata CIDRs at socket connect time; route through egress proxy |
| `pre-receive` hook timeout | Hook scans full repository history on new branch creation (`$ZERO_OID`) | Use `git rev-list <new> --not --all` and quarantine-aware object checks |
| Slow API responses under bot polling | CI tools poll REST endpoints every second instead of subscribing to events | Enforce `ETag`/`If-None-Match` conditional requests, rate-limit headers (`Retry-After`), and push-based webhooks |
