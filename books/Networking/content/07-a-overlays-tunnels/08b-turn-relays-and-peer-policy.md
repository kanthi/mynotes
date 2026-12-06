---
title: 'TURN Relays: Credentials, Permissions and Peer Policy'
---

# TURN Relays: Credentials, Permissions and Peer Policy

When direct ICE hole punching fails—typically behind symmetric (endpoint-dependent mapping) NATs, carrier-grade NAT with strict port allocation, or enterprise firewalls that block all outbound UDP—WebRTC and real-time media sessions fall back to **TURN (Traversal Using Relays around NAT, RFC 8656)**. A TURN server sits on a public IPv4/IPv6 address and allocates a relayed transport address on behalf of a client, forwarding media packets between the client and its remote peers.

Because a TURN server is a public bandwidth amplifier and a potential open proxy into internal networks, operating one safely requires strict credential lifetimes, explicit per-peer permissions, and rigorous IP/port policy enforcement.

## Allocation Lifecycle, Permissions, and Channels

A TURN client communicates with the relay over UDP, TCP, TLS (`turns:` on TCP/443), or DTLS. Unlike STUN, which only reflects a client's reflexive address, TURN maintains stateful allocations on the server:

1. **Allocate**: The client sends an authenticated `Allocate` request specifying `REQUESTED-TRANSPORT` (UDP, protocol `17`) and `LIFETIME` (default 600 seconds). The server binds a public UDP socket (the **relayed transport address**) and returns it in `XOR-RELAYED-ADDRESS`.
2. **CreatePermission**: Before the relay forwards any packet from a peer `P` back to the client, the client must install a permission for `P`'s IP address (port-independent, 300-second lifetime). Unsolicited packets from IPs without an active permission are dropped at the relay, preventing third-party reflection attacks against the client.
3. **Send / Data Indications vs. ChannelBind**: Initially, the client wraps outgoing payloads in `Send` indications (36+ bytes of STUN header overhead per packet). For steady-state RTP/DTLS media, the client sends `ChannelBind` to map `(ChannelNumber 0x4000–0x7FFE, PeerIP:Port)` to a 4-byte **ChannelData** header, cutting per-packet framing overhead from 36 bytes to 4 bytes.

> [!IMPORTANT]
> Allocate TURN relays on `turns:<host>:443` (TLS over TCP/443) alongside UDP/3478. Strict corporate proxies and hotel/airport Wi-Fi networks frequently block UDP/3478 and non-443 TCP, leaving TLS on port 443 as the only viable fallback. Note that TCP-to-UDP relaying introduces head-of-line blocking on the client-to-relay leg, so ICE should still prioritize UDP relay candidates over TCP/TLS relay candidates.

## Short-Term vs. Time-Limited REST Credentials

Hardcoding static long-lived `lt-cred-mech` usernames and passwords into client JavaScript or mobile binaries allows anyone to extract the credentials and abuse the relay indefinitely. Production deployments use **REST API time-limited HMAC credentials** (originally specified in `draft-uberti-behave-turn-rest` and supported by `coturn`, `pion/turn`, and `eturnal`).

Both the application backend (signaling server) and the TURN server share a high-entropy `static-auth-secret`. When a user authenticates to the application, the backend mints an ephemeral credential valid for a bounded window (for example, 12 or 24 hours) without making any network call to the TURN server:

- `username`: `<unix_expiry_timestamp>:<opaque_user_id>` (e.g., `1767225600:alice`)
- `credential`: `base64(HMAC-SHA1(static-auth-secret, username))`

When the TURN server receives an `Allocate` request, it parses the timestamp prefix from `USERNAME`, rejects it immediately if `now > expiry_timestamp`, and recomputes `HMAC-SHA1` locally to verify the `MESSAGE-INTEGRITY` attribute.

```python
#!/usr/bin/env python3
"""Generate time-limited TURN REST credentials compatible with coturn/eturnal."""
import base64
import hashlib
import hmac
import json
import time


def mint_turn_credentials(
    secret: str, user_id: str, ttl_seconds: int = 43200
) -> dict[str, object]:
    expiry = int(time.time()) + ttl_seconds
    username = f"{expiry}:{user_id}"
    digest = hmac.new(
        secret.encode("utf-8"),
        username.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    credential = base64.b64encode(digest).decode("ascii")
    return {
        "urls": [
            "turn:turn.example.net:3478?transport=udp",
            "turns:turn.example.net:443?transport=tcp",
        ],
        "username": username,
        "credential": credential,
        "ttl_seconds": ttl_seconds,
    }


if __name__ == "__main__":
    print(json.dumps(mint_turn_credentials("replace-with-256bit-secret", "user-42"), indent=2))
```

> [!CAUTION]
> Keep `ttl_seconds` short (1–12 hours) and never return `static-auth-secret` to clients. Rotate `static-auth-secret` periodically; `coturn` supports multiple `static-auth-secret` lines simultaneously so you can overlap old and new secrets during zero-downtime rotation.

## Peer Policy and SSRF Prevention

Because a TURN server accepts a client's `XOR-PEER-ADDRESS` in `CreatePermission`, `Send`, and `ChannelBind` requests, an unhardened relay acts as an **open SSRF (Server-Side Request Forgery) proxy** into the host's loopback, VPC metadata services (`169.254.169.254`), and private RFC 1918 / RFC 4193 subnets.

Every production TURN configuration must explicitly deny private, loopback, link-local, multicast, and metadata address ranges for peer connections:

```text
# /etc/turnserver.conf (coturn) — hardened peer policy & REST auth
listening-port=3478
tls-listening-port=443
fingerprint
use-auth-secret
static-auth-secret=REPLACE_WITH_64_CHAR_HEX_SECRET
realm=turn.example.net

# Certificates for turns: on TCP/443
cert=/etc/letsencrypt/live/turn.example.net/fullchain.pem
pkey=/etc/letsencrypt/live/turn.example.net/privkey.pem
no-tlsv1
no-tlsv1_1

# Prevent SSRF / internal network pivoting via CreatePermission / ChannelBind
no-loopback-peers
no-multicast-peers
denied-peer-ip=0.0.0.0-0.255.255.255
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=100.64.0.0-100.127.255.255
denied-peer-ip=127.0.0.0-127.255.255.255
denied-peer-ip=169.254.0.0-169.254.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.0.0.0-192.0.0.255
denied-peer-ip=192.0.2.0-192.0.2.255
denied-peer-ip=192.168.0.0-192.168.255.255
denied-peer-ip=198.18.0.0-198.19.255.255
denied-peer-ip=224.0.0.0-255.255.255.255
denied-peer-ip=::1
denied-peer-ip=fc00::-fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff
denied-peer-ip=fe80::-febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff

# Quota and DoS protection
user-quota=12
total-quota=1200
max-bps=2000000
stale-nonce=600
no-cli
```

Note the inclusion of `100.64.0.0/10` (CGNAT / Tailscale / cloud internal) and `169.254.0.0/16` (cloud instance metadata). If your TURN server sits inside a VPC where clients legitimately relay to a media server (SFU) on a private IP, use `allowed-peer-ip=<sfu-ip>` *after* the broad `denied-peer-ip` rules to whitelist only the SFU's exact IP and media port range.

## Bandwidth Quotas, Port Ranges, and Failure Modes

TURN servers are I/O-bound and port-bound. Each active allocation consumes one UDP socket in the relay port range (commonly `49152–65535`, giving ~16,383 allocations per public IP).

- **File descriptor exhaustion**: Raise `LimitNOFILE=1048576` in the systemd unit for `coturn` or `eturnal`; Linux's default `1024` or `4096` soft limit will drop new allocations under modest concurrency.
- **Conntrack table overflow**: Every relayed flow creates two conntrack entries if stateful firewalling is active on the relay host. For dedicated TURN nodes, either raise `net.netfilter.nf_conntrack_max` or bypass conntrack (`NOTRACK` in `nftables` raw table) on the relay UDP port range `49152–65535` while keeping stateful rules on SSH and management ports.
- **UDP buffer drops**: Increase `net.core.rmem_max` and `net.core.wmem_max` (for example, to `16777216`) to absorb micro-bursts from high-bitrate video or simulcast keyframes.
- **Port-restricted peer firewalls**: Remember that a TURN relay forwards packets to the peer *from* `XOR-RELAYED-ADDRESS` in `49152–65535`. If the peer's firewall blocks outbound UDP to high ports, the peer itself must also use TURN over TCP/443, and the two TURN servers will relay between each other on `49152–65535`.
