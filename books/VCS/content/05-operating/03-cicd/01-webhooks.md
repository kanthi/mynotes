---
title: Webhooks and Event-Driven CI
---

# Webhooks and Event-Driven CI

Webhooks are the HTTP push boundary connecting a VCS server to external automation—external CI engines (Jenkins, Buildkite, Tekton), GitOps controllers (Argo CD, Flux), security scanners, and ChatOps bots. Because webhooks traverse untrusted networks and trigger code execution or deployments, a production webhook receiver must treat every incoming HTTP request as **untrusted, potentially duplicated, and latency-sensitive**.

## Anatomy of a VCS Webhook

When a repository event occurs, the VCS server sends an HTTP `POST` with a JSON body and platform-specific metadata headers:

| Header / Field | GitHub | GitLab | Forgejo / Gitea |
| :--- | :--- | :--- | :--- |
| **Event type** | `X-GitHub-Event` (`push`, `pull_request`) | `X-Gitlab-Event` (`Push Hook`) | `X-Forgejo-Event` / `X-Gitea-Event` |
| **Delivery ID** | `X-GitHub-Delivery` (UUID) | `X-Gitlab-Event-UUID` (UUID) | `X-Forgejo-Delivery` (UUID) |
| **Authentication** | `X-Hub-Signature-256` (`sha256=<hex>`) | `X-Gitlab-Token` (shared secret) | `X-Forgejo-Signature` (`<hex>` HMAC-SHA256) |

For a `push` event, the payload carries `ref` (`refs/heads/main`), `before` (`old_oid`), `after` (`new_oid`), `repository.clone_url`, and `sender`.

## Cryptographic Verification (HMAC-SHA256)

Never rely solely on IP allowlists or obscurity of the webhook URL. Always verify the cryptographic signature using a shared secret stored in your secrets manager:

1. **Hash the exact raw request body bytes**—never parse the JSON and re-serialize it (`json.dumps`), because whitespace or key-order differences will invalidate the HMAC digest.
2. **Use constant-time comparison** (`hmac.compare_digest` in Python, `crypto.timingSafeEqual` in Node.js, `hmac.Equal` in Go) to prevent timing side-channel attacks.
3. **Reject missing or malformed headers** with `401 Unauthorized` or `403 Forbidden` before touching any downstream queue or parser.

> [!WARNING]
> GitLab's `X-Gitlab-Token` sends the shared secret in plaintext inside the HTTP header rather than computing an HMAC over the payload. Always enforce **TLS (HTTPS)** on webhook endpoints so the token cannot be sniffed in transit, and compare it with `hmac.compare_digest` on the server.

## Ingestion Decoupling, Idempotency, and Backpressure

VCS platforms enforce strict HTTP response timeouts (typically **10 seconds** on GitHub and GitLab). If your webhook handler runs `git clone` or triggers a synchronous build before returning `200`/`202`, the VCS server times out, marks the delivery failed, and—worse—may retry or disable the webhook after repeated failures.

Production webhook architecture splits **ingestion** from **execution**:

1. **Verify & Enqueue (< 200 ms)**: Read raw bytes, verify HMAC signature, check `X-GitHub-Delivery` against a short-TTL deduplication store (Redis `SET NX EX 86400` or a Postgres unique index), push the event onto a durable queue (SQS, NATS JetStream, Redis Streams, RabbitMQ), and immediately return `202 Accepted`.
2. **Async Workers**: Pull from the queue with bounded concurrency, preventing a sudden 500-branch monorepo tag push from exhausting runner CPU or memory.
3. **Dead-Letter Queue (DLQ) & Reconciliation**: Route poison payloads to a DLQ, and remember that webhooks are **best-effort**: for critical GitOps or compliance pipelines, pair webhook triggers with a periodic polling fallback (e.g., every 3–5 minutes) so a missed webhook during maintenance never leaves production out of sync.

## Network Security and Self-Hosted Receivers

Exposing an internal CI controller (like Tekton EventListener or Jenkins) to the public internet solely to receive SaaS GitHub/GitLab webhooks expands your attack surface. Two patterns avoid direct public exposure:

- **Cloudflare Tunnel / Tailscale Funnel / Reverse Proxy with mTLS**: Terminate TLS at an edge proxy that enforces HMAC or IP allowlists before forwarding to the private VPC.
- **Outbound-only webhook relays**: For local development or air-gapped-egress labs, use an outbound WebSocket relay (`smee-client`, `gh webhook forward`) so the receiver opens an outbound connection rather than listening on a public port.

## Runnable Example: Production-Pattern Webhook Receiver in Python

This self-contained Python 3 server verifies `X-Hub-Signature-256` over raw bytes with `hmac.compare_digest`, deduplicates by `X-GitHub-Delivery`, enqueues events to an in-process worker thread, and returns `202 Accepted` immediately.

```python
#!/usr/bin/env python3
"""Minimal verified, deduplicated, async GitHub-compatible webhook receiver."""
import hashlib
import hmac
import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "dev-secret-change-me").encode("utf-8")
EVENT_QUEUE: queue.Queue[dict] = queue.Queue(maxsize=1000)
SEEN_DELIVERIES: set[str] = set()
SEEN_LOCK = threading.Lock()


def verify_signature(raw_body: bytes, header_sig: str | None) -> bool:
    if not header_sig or not header_sig.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_sig)


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/webhook":
            self.send_error(404, "Not Found")
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 5 * 1024 * 1024:
            self.send_error(413, "Payload invalid or too large")
            return

        raw_body = self.rfile.read(length)
        sig = self.headers.get("X-Hub-Signature-256")
        if not verify_signature(raw_body, sig):
            self.send_error(401, "Invalid signature")
            return

        delivery_id = self.headers.get("X-GitHub-Delivery", "")
        event_type = self.headers.get("X-GitHub-Event", "unknown")

        if delivery_id:
            with SEEN_LOCK:
                if delivery_id in SEEN_DELIVERIES:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"status":"duplicate_ignored"}')
                    return
                SEEN_DELIVERIES.add(delivery_id)

        payload = json.loads(raw_body.decode("utf-8"))
        try:
            EVENT_QUEUE.put_nowait({
                "delivery_id": delivery_id,
                "event": event_type,
                "ref": payload.get("ref"),
                "after": payload.get("after"),
            })
        except queue.Full:
            self.send_error(503, "Queue saturated")
            return

        self.send_response(202)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"accepted"}')


def worker() -> None:
    while True:
        item = EVENT_QUEUE.get()
        try:
            print(f"[worker] processing {item['event']} ref={item['ref']} oid={item['after']}")
        finally:
            EVENT_QUEUE.task_done()


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    server = HTTPServer(("127.0.0.1", 8080), WebhookHandler)
    print("Listening on http://127.0.0.1:8080/webhook")
    server.serve_forever()
```

Test it locally in another terminal by computing a valid HMAC signature with `openssl`:

```bash
BODY='{"ref":"refs/heads/main","after":"abc123def456"}'
SIG="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "dev-secret-change-me" | awk '{print $2}')"

curl -i -X POST http://127.0.0.1:8080/webhook \
  -H "Content-Type: application/json" \
  -H "X-GitHub-Event: push" \
  -H "X-GitHub-Delivery: 11111111-2222-3333-4444-555555555555" \
  -H "X-Hub-Signature-256: $SIG" \
  -d "$BODY"
```

## Common Failure Modes

- **Reverse-proxy body mutation**: Web frameworks or API gateways that parse and re-encode JSON middleware before your handler reads the body break HMAC verification (`401 Invalid signature` on every request). Always capture the raw byte stream before any JSON middleware runs.
- **Synchronous timeout retry storms**: Returning after 12 seconds causes the VCS platform to mark the delivery timed out and retry, launching duplicate builds while the first build is still running.
- **SSRF on self-hosted Git servers**: On self-hosted GitLab or Forgejo instances, allowing arbitrary users to register repository webhooks pointing to `http://169.254.169.254/` or internal cluster IPs creates a Server-Side Request Forgery (SSRF) vector. Configure outbound webhook IP allow/deny lists in the Git server's admin settings.
