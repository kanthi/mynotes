---
title: 'NAT Traversal: STUN, Hole Punching and When You Need a Relay'
---

# NAT Traversal: STUN, Hole Punching and When You Need a Relay

Peer-to-peer overlays—WireGuard meshes (Tailscale, Netbird, Headscale), WebRTC, and QUIC-based dataplanes—all hit the same wall: most endpoints sit behind one or more layers of **Network Address Translation (NAT)** or stateful firewalls. Neither peer has a publicly reachable IP address, and neither firewall permits unsolicited inbound UDP packets.

NAT traversal solves this without manual port forwarding by combining three mechanisms: **STUN** (discovering your own public mapping), **UDP hole punching** (priming both stateful NAT tables simultaneously), and **relays** (TURN/DERP) when asymmetric or Carrier-Grade NAT makes direct punching impossible.

## NAT Mapping and Filtering Taxonomy (RFC 4787)

Whether two peers can punch a direct UDP path depends on two independent behaviors defined in **RFC 4787** for a NAT gateway:

1. **Mapping Behavior** (how the NAT assigns `PublicIP:PublicPort` for outbound packets from `InternalIP:InternalPort`):
   - **Endpoint-Independent Mapping (EIM)**: Every packet from `10.0.0.5:51820` maps to the same `203.0.113.9:41234`, regardless of destination IP or port.
   - **Address-Dependent / Address-and-Port-Dependent Mapping (ADM / APDM, often called "Symmetric NAT")**: Sending from `10.0.0.5:51820` to STUN server `A` creates `203.0.113.9:41234`, but sending to Peer `B` creates a *different* external port `203.0.113.9:58911`.

2. **Filtering Behavior** (which external packets are allowed back to `10.0.0.5:51820` through `203.0.113.9:41234`):
   - **Endpoint-Independent Filtering (EIF)**: Any external host can send to `203.0.113.9:41234` once the mapping exists.
   - **Address-Dependent Filtering (ADF)** / **Address-and-Port-Dependent Filtering (APDF)**: Only the exact external `IP` (or `IP:Port`) that `10.0.0.5:51820` previously sent a packet *to* is allowed back in.

| Peer A NAT | Peer B NAT | Direct Hole Punching? | Mechanism |
| :--- | :--- | :--- | :--- |
| **EIM** (any filter) | **EIM** (any filter) | **Yes** | STUN-discovered `IP:Port` works directly |
| **EIM** (any filter) | **APDM (Symmetric)** | **Usually Yes (with Birthday Paradox / Port Prediction)** | EIM peer holds a fixed port; APDM peer initiates or sprays ports |
| **APDM (Symmetric)** | **APDM (Symmetric)** | **No (requires relay)** | Neither peer knows the port the other's NAT will allocate for the peer |

## How STUN Discovers Your Reflexive Address

**STUN (Session Traversal Utilities for NAT, RFC 8489)** is a lightweight request/response protocol over UDP/3478 (or TLS/5349). A peer sends a `Binding Request` from its local socket (e.g., the same UDP socket WireGuard or WebRTC uses) to a public STUN server. The STUN server reads the packet's source IP and source port *after* NAT translation and returns them inside an `XOR-MAPPED-ADDRESS` attribute.

```text
Peer A (10.0.0.5:51820) ---> NAT A (allocates 198.51.100.4:62100) ---> STUN Server (UDP/3478)
Peer A <--- XOR-MAPPED-ADDRESS: 198.51.100.4:62100 <--- STUN Server
```

Why `XOR-MAPPED-ADDRESS`? Legacy ALGs (Application Layer Gateways) inside cheap home routers inspect packet payloads for raw IPv4 bytes and rewrite them, corrupting STUN responses. XORing the mapped IP and port with the STUN magic cookie (`0x2112A442`) prevents ALGs from tampering with the payload.

### Inspecting Your NAT Behavior in Python

You can query a public STUN server from the same local UDP port to observe your reflexive `IP:Port`, and compare responses from two different STUN servers (or two different ports on the same server) to detect Symmetric NAT (APDM).

```python
#!/usr/bin/env python3
"""Minimal RFC 8489 STUN Binding Request to inspect reflexive IP:Port."""
import os
import socket
import struct

MAGIC_COOKIE = 0x2112A442
STUN_SERVERS = [
    ("stun.cloudflare.com", 3478),
    ("stun.l.google.com", 19302),
]

def stun_query(sock: socket.socket, host: str, port: int) -> tuple[str, int]:
    tx_id = os.urandom(12)
    # Header: Type=0x0001 (Binding Request), Length=0, Magic Cookie, 12B TxID
    req = struct.pack("!HHI12s", 0x0001, 0, MAGIC_COOKIE, tx_id)
    sock.sendto(req, (host, port))
    data, _ = sock.recvfrom(2048)

    msg_type, msg_len, cookie = struct.unpack("!HHI", data[:8])
    if msg_type != 0x0101 or cookie != MAGIC_COOKIE or data[8:20] != tx_id:
        raise RuntimeError("Invalid STUN Binding Response")

    offset = 20
    while offset < 20 + msg_len:
        attr_type, attr_len = struct.unpack("!HH", data[offset:offset + 4])
        val = data[offset + 4:offset + 4 + attr_len]
        if attr_type == 0x0020:  # XOR-MAPPED-ADDRESS
            _, family, xport = struct.unpack("!BBH", val[:4])
            mapped_port = xport ^ (MAGIC_COOKIE >> 16)
            if family == 0x01:  # IPv4
                xip = struct.unpack("!I", val[4:8])[0]
                mapped_ip = socket.inet_ntoa(struct.pack("!I", xip ^ MAGIC_COOKIE))
                return mapped_ip, mapped_port
        offset += 4 + ((attr_len + 3) & ~3)  # 4-byte padded
    raise RuntimeError("XOR-MAPPED-ADDRESS not found")

if __name__ == "__main__":
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(3.0)
    sock.bind(("0.0.0.0", 0))
    local_port = sock.getsockname()[1]
    print(f"Local UDP port: {local_port}")
    for host, port in STUN_SERVERS:
        ip, mport = stun_query(sock, host, port)
        print(f"{host}:{port} -> {ip}:{mport}")
```

If both STUN servers return the **same** external port, your NAT uses **Endpoint-Independent Mapping (EIM)**. If the external port changes between servers, your NAT is **Symmetric (APDM)**.

## Coordinated UDP Hole Punching

STUN alone only tells Peer A its own external address. To establish a direct tunnel between Peer A and Peer B (both behind APDF firewalls):

1. **Signaling**: Both peers maintain a lightweight control channel to a coordination server (e.g., Tailscale coordination server, WebRTC ICE signaling, or Matrix). Both report their STUN-discovered `IP:Port` candidates.
2. **Simultaneous Open**: At roughly the same instant, Peer A sends a UDP packet to Peer B's public `IP:Port`, and Peer B sends a UDP packet to Peer A's public `IP:Port`.
3. **State Priming**:
   - Peer A's first packet leaves NAT A, creating an outbound conntrack state `(A_priv -> B_pub)`, and is **dropped** by NAT B because NAT B hasn't seen an outbound packet to `A_pub` yet.
   - Peer B's first packet leaves NAT B, creating `(B_priv -> A_pub)`, and is **accepted** by NAT A because NAT A already has `(A_priv -> B_pub)` in its state table!
   - Subsequent packets in both directions pass cleanly through both NATs.

> [!NOTE]
> **Hairpinning**: When two peers sit behind the *same* NAT gateway and try to reach each other using their public `IP:Port`, the NAT must support **hairpin translation** (looping an outbound-addressed packet back to another internal host). Always exchange **local LAN interface IPs** alongside STUN reflexive IPs (as ICE and Tailscale do) so same-LAN peers connect directly without touching the NAT.

### Hard NATs: Port Spraying and Birthday Paradox

When **one** side is EIM and the **other** side is Symmetric (APDM) with randomized port allocation, the APDM side knows the EIM peer's exact `IP:Port`, while the EIM side does not know which port the APDM NAT will pick. Modern hole punchers (such as Tailscale's `magicsock`) solve this probabilistically: the EIM peer opens a small burst of probes to candidate ports (or the APDM peer opens 256 sockets while the EIM peer probes 256 random ports—by the **Birthday Paradox**, $256 \times 256 = 65536$ pairs yields a >63% collision probability in a single round).

## When Hole Punching Fails: Relays (TURN / DERP)

Even with port spraying, direct UDP hole punching fails in several real-world environments:

- **Double Symmetric NAT / Carrier-Grade NAT (CGNAT)**: Both peers sit behind APDM NATs (common on cellular LTE/5G and enterprise egress proxies) where ports are randomized per destination.
- **Strict Enterprise Firewalls**: UDP is blocked entirely, forcing fallback to **TCP/443** or **TLS over 443** (e.g., TURN-over-TLS or Tailscale DERP over HTTPS).
- **IPv4/IPv6 Mismatch**: One peer has IPv6-only connectivity and the other is behind IPv4-only NAT without NAT64.

In these cases, traffic flows through a **relay** (such as [TURN Relays and Peer Policy](08b-turn-relays-and-peer-policy.md)): both peers make outbound connections to a mutually reachable relay server, which forwards packets between them. Modern overlays treat relays as a **first-class fallback**: sessions start immediately over the relay (zero connection delay) while ICE/STUN hole punching runs asynchronously in the background and upgrades the path to direct P2P as soon as a direct probe succeeds.

## Keepalives and Failure Modes

### 1. NAT Conntrack Timeout Expiry

Stateful NAT gateways garbage-collect idle UDP mappings aggressively—often after **30 to 120 seconds** (far shorter than TCP's 2-hour timeout). If a WireGuard or QUIC tunnel goes silent for 3 minutes, the NAT deletes the mapping and the next inbound packet from the remote peer is silently dropped.

**Mitigation**: Configure `PersistentKeepalive = 25` (in WireGuard) or 15–25s ICE consent/STUN keepalives whenever at least one peer is behind NAT.

### 2. Port-Preservation Collisions

Many NATs try to preserve the internal source port (`51820 -> 51820`). If two hosts behind the same NAT both run WireGuard on UDP `51820` talking to the same remote server, the first host gets `51820` and the second gets a translated port (e.g., `1024`), or worse, some broken consumer routers overwrite the first host's state. Bind clients behind NAT to ephemeral ports (`ListenPort` unset) unless port-forwarded.
