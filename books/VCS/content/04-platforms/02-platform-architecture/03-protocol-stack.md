---
title: The Protocol Stack
---

# The Protocol Stack

A Git hosting platform speaks a layered protocol stack. Client-facing Git transports move packfiles efficiently over untrusted networks, while internal control-plane protocols coordinate authentication, RPC storage, webhooks, and CI/CD federation.

## Client-Facing Git Transports

### 1. SSH Transport (`ssh://` and SCP-style `git@host:org/repo.git`)

SSH provides mutual host/client authentication via asymmetric keys (`ed25519`, `ecdsa`, `rsa`) without needing per-request bearer tokens.

1. Client opens an encrypted SSH session to the forge's SSH daemon (usually under a single shared Unix user `git`).
2. The SSH daemon looks up the presented public key fingerprint in the forge's database to identify the user—not by Unix username.
3. The server restricts the session via `command="..."` in `authorized_keys` (or an internal Go SSH server) and inspects `SSH_ORIGINAL_COMMAND`, which is strictly one of `git-upload-pack 'org/repo.git'` or `git-receive-pack 'org/repo.git'`.

SSH excels for interactive developer workstations because keys are long-lived and require no token helper. Its primary drawback in enterprise networks is that corporate HTTP proxies and L7 load balancers cannot inspect or cache SSH streams.

### 2. Smart HTTP(S) (`https://host/org/repo.git`)

Smart HTTP tunnels Git's bidirectional pack negotiation over standard HTTP/1.1 or HTTP/2 endpoints:

- `GET /org/repo.git/info/refs?service=git-upload-pack`: Capability and ref discovery.
- `POST /org/repo.git/git-upload-pack`: Packfile negotiation and streaming download (`clone` / `fetch`).
- `POST /org/repo.git/git-receive-pack`: Ref updates and packfile upload (`push`).

Responses use **pkt-line** framing: each line is prefixed by a 4-hex-digit byte length (including the 4-byte prefix itself), with `0000` acting as a flush packet delimiter.

Smart HTTP integrates cleanly with TLS termination, OAuth2/OIDC personal access tokens, short-lived CI job tokens, and CDN/edge caching.

### 3. Git Wire Protocol v2

In Git Protocol v1, the server immediately dumps **every ref** in the repository during the initial `GET /info/refs` handshake. On monorepos or busy forges with 200,000+ tags and PR refs, a 10 MB+ ref advertisement is transferred even when the client only wants to fetch `refs/heads/main`.

Protocol v2 (`Git-Protocol: version=2` HTTP header or SSH environment variable) fixes this by inverting the handshake:

1. The server advertises only its capabilities (`agent`, `ls-refs`, `fetch`, `object-format=sha256`, `packfile-uris`).
2. The client sends a `command=ls-refs` request filtered by `ref-prefix refs/heads/main`.
3. The client sends `command=fetch` with `want`/`have` negotiation.

You can observe Protocol v2 capability advertisement directly with `curl`:

```bash
curl -sS -H "Git-Protocol: version=2" \
  "https://github.com/git/git.git/info/refs?service=git-upload-pack" | head -n 15
```

```text
001e# service=git-upload-pack
0000000eversion 2
0022agent=git/github-g750f03e689c7
0013ls-refs=unborn
0027fetch=shallow wait-for-done filter
0012server-option
0017object-format=sha1
0000
```

> [!WARNING]
> If an L7 reverse proxy or WAF strips the `Git-Protocol` HTTP header, every client silently falls back to Protocol v1, causing sudden bandwidth spikes and slow `git fetch` latency on large repositories.

## Control-Plane and Automation Protocols

| Layer | Protocol / Format | Purpose | Security Mechanism |
| :--- | :--- | :--- | :--- |
| **Git RPC (Internal)** | gRPC / Protocol Buffers | Decouples web workers from bare Git disk storage | mTLS + shared secret bearer token |
| **Platform APIs** | REST (JSON) & GraphQL | Repo provisioning, PR/issue automation, status checks | Fine-grained PATs, GitHub/Forgejo App JWTs |
| **Event Delivery** | Outbound HTTP `POST` Webhooks | Notify external CI, chat, and security scanners | HMAC-SHA256 payload signature + TLS |
| **Runner Auth** | OIDC JWT (`id_token`) | Federation from CI jobs to AWS/GCP/Azure without static keys | Short-lived signed JWT verified via JWKS |

### Verifying Outbound Webhook Signatures

Platforms authenticate outbound webhooks by signing the raw HTTP request body with a shared secret and sending the digest in a header (such as `X-Hub-Signature-256` or `X-Forgejo-Signature`). Receivers must validate the signature against the **raw** bytes using a constant-time comparison function:

```python
#!/usr/bin/env python3
"""Constant-time HMAC-SHA256 verification for forge webhooks."""

import hashlib
import hmac


def verify_webhook(raw_body: bytes, signature_header: str, secret: str) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        key=secret.encode("utf-8"),
        msg=raw_body,
        digestmod=hashlib.sha256,
    ).hexdigest()
    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)


if __name__ == "__main__":
    sample_secret = "whsec_prod_example"
    sample_payload = b'{"ref":"refs/heads/main","after":"a1b2c3d4"}'
    sig = "sha256=" + hmac.new(
        sample_secret.encode(), sample_payload, hashlib.sha256
    ).hexdigest()
    assert verify_webhook(sample_payload, sig, sample_secret)
    assert not verify_webhook(sample_payload, "sha256=" + "0" * 64, sample_secret)
    print("Webhook signature verification passed.")
```

## Protocol-Layer Failure Modes

1. **Reverse-proxy request buffering**: NGINX defaults to `proxy_request_buffering on`, spooling an entire multi-gigabyte `git-receive-pack` push to temporary disk before forwarding it to the upstream Git server, causing client timeouts and `504 Gateway Timeout` errors.
2. **HTTP/2 `Expect: 100-continue` mismatches**: Older Git clients and corporate proxies sometimes mishandle `100-continue` handshakes on authenticated `POST /git-receive-pack` requests, triggering redundant double-uploads of large packfiles.
3. **JSON re-serialization before HMAC verification**: Parsing an incoming webhook body into a dictionary and re-dumping it to JSON changes whitespace and key order, causing valid HMAC-SHA256 signatures to fail verification.
4. **SSH `MaxStartups` exhaustion**: High-concurrency CI fleets cloning hundreds of repositories simultaneously over SSH hit OpenSSH's default `MaxStartups 10:30:100` limit, dropping unauthenticated handshakes with `kex_exchange_identification: Connection closed by remote host`.
