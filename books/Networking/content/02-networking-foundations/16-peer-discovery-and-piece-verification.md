# Peer Discovery and Piece Verification

Client-server downloads bottleneck at the origin's egress bandwidth. Peer-assisted distribution—used in BitTorrent v2, IPFS, OCI/container registries with P2P mirrors (Dragonfly, Kraken), and large ML weight distribution—separates **who has the data** (peer discovery) from **whether the data is authentic** (cryptographic piece verification).

![Directory peer discovery and direct peer piece verification against a publisher manifest](../../images/diagram-map-peer-pieces.svg)

## Separating Discovery from Verification

In a peer-to-peer transfer, peers are untrusted: any node can serve corrupted bytes, truncated chunks, or malicious payloads. Trust is therefore anchored in a **publisher-signed or content-addressed manifest** rather than in the transport peer itself.

1. **Manifest / Metadata**: Describes the file(s), fixed piece size (e.g., 256 KiB to 4 MiB), and the cryptographic hash (typically SHA-256) of every piece, rolled up into a root identifier (InfoHash v2, Merkle root, or OCI digest).
2. **Directory / Tracker / DHT**: Maps that root identifier to a list of `(ip, port)` endpoints currently holding pieces.
3. **Peer Wire Transfer**: The downloader opens direct connections to multiple peers in parallel, fetches missing pieces out of order, verifies each piece's hash immediately upon receipt, and only then marks the piece valid and advertises it to other peers.

## Peer Discovery Mechanisms

Production P2P systems combine centralized directories with decentralized routing tables:

| Mechanism | How It Works | Trade-offs |
| :--- | :--- | :--- |
| **HTTP/HTTPS Tracker or Directory** | Central service maintains an in-memory map of `info_hash -> [(ip, port), ...]` refreshed on periodic `announce` calls | Simple, low latency (1 RTT); single point of failure unless replicated |
| **Kademlia DHT (Trackerless)** | Peers form an overlay network where node IDs and content keys share a 160-bit or 256-bit space; distance is `XOR(a, b)` | Resilient to tracker outages; lookup takes `O(log N)` UDP round trips |
| **mDNS / Local Peer Discovery** | Multicast `224.0.0.251:5353` or `239.192.152.143:6771` announces swarms on the local L2 broadcast domain | Zero WAN egress for cluster nodes or office LANs; limited to single subnet |
| **PEX (Peer Exchange)** | Connected peers periodically share subsets of other healthy peers they are exchanging pieces with | Rapidly discovers new peers without hammering trackers |

### NAT Traversal for Direct Peer Connections

When both East and North sit behind stateful NATs, neither can accept unsolicited inbound connections. Production systems handle this with:
- **UPnP IGD / NAT-PMP / PCP**: Explicit port-mapping requests to residential routers.
- **UDP Hole Punching (ICE/STUN)**: A rendezvous server observes each peer's external `(ip, port)` and coordinates simultaneous outbound UDP packets so both NATs create matching `conntrack` state.
- **Relay Fallback (TURN / Circuit Relay)**: If either peer sits behind a strict symmetric NAT (which allocates a new external port per destination), traffic falls back to a public relay.

## Piece Selection and Pipelining

Downloading pieces sequentially creates a "last-piece bottleneck" where all peers hold the same early chunks and nobody holds the tail. Instead, peers use:

- **Rarest-First Selection**: Peers exchange bitfields (`HAVE` / `BITFIELD`) showing which pieces they hold. A downloader prioritizes pieces held by the fewest peers in the swarm, increasing piece diversity and preventing swarm extinction if the initial seeder leaves.
- **Request Pipelining**: Over high-BDP (Bandwidth-Delay Product) links, requesting one 16 KiB block per RTT caps throughput. Clients keep 16–64 block requests in flight per peer connection.
- **Endgame Mode**: For the final few blocks of a download, the client broadcasts requests for the remaining blocks to all connected peers simultaneously and sends `CANCEL` messages as soon as the first copy arrives, preventing one slow peer from stalling completion.

## Cryptographic Piece Verification

Flat SHA-1/SHA-256 piece lists work for static files, while **Merkle trees** (used in BitTorrent v2 / BEP 52 and IPFS/IPLD) enable per-block verification and deduplication across files:

- Each file is divided into fixed-size leaf blocks (e.g., 16 KiB).
- Adjacent pairs of hashes are concatenated and hashed recursively up to a single **Merkle root**.
- A peer can verify a single 16 KiB block using only `O(log N)` sibling hashes (the Merkle audit path) without waiting for an entire multi-megabyte piece to finish downloading.

```python
#!/usr/bin/env python3
"""Minimal manifest generator and cryptographic piece verifier."""

import hashlib
from dataclasses import dataclass
from typing import List


@dataclass
class Manifest:
    filename: str
    piece_size: int
    total_size: int
    piece_hashes: List[str]
    manifest_root: str


def build_manifest(data: bytes, filename: str, piece_size: int = 1024) -> Manifest:
    pieces = [data[i : i + piece_size] for i in range(0, len(data), piece_size)]
    piece_hashes = [hashlib.sha256(p).hexdigest() for p in pieces]
    root = hashlib.sha256("".join(piece_hashes).encode("ascii")).hexdigest()
    return Manifest(
        filename=filename,
        piece_size=piece_size,
        total_size=len(data),
        piece_hashes=piece_hashes,
        manifest_root=root,
    )


def verify_piece(manifest: Manifest, index: int, payload: bytes) -> bool:
    if index < 0 or index >= len(manifest.piece_hashes):
        return False
    digest = hashlib.sha256(payload).hexdigest()
    return digest == manifest.piece_hashes[index]


if __name__ == "__main__":
    raw_map = b"SECTOR-NORTH-DATA..." * 150
    manifest = build_manifest(raw_map, "city-map.bin", piece_size=512)

    # Simulate valid piece 0 from North and tampered piece 1 from a bad peer
    piece_0 = raw_map[0:512]
    piece_1_corrupt = b"\x00" * 512

    print(f"Manifest root: {manifest.manifest_root[:16]}... ({len(manifest.piece_hashes)} pieces)")
    print(f"Piece 0 valid: {verify_piece(manifest, 0, piece_0)}")
    print(f"Piece 1 valid: {verify_piece(manifest, 1, piece_1_corrupt)}")
```

> [!TIP]
> Always verify the **manifest itself** against an out-of-band root digest (e.g., signed JSON over HTTPS, DNSSEC-pinned TXT record, or an immutable OCI image digest `sha256:...`). Verifying pieces against an unauthenticated manifest only proves consistency with whatever the attacker handed you.

## Production Failure Modes

### 1. Piece Poisoning and Hash-Fail Storms

A malicious or faulty peer (bad RAM, buggy NIC checksum offload) sends valid-looking frames whose bytes fail SHA-256 verification. Without per-peer attribution (tracking which peer supplied which 16 KiB sub-block within a piece), the client cannot identify which peer poisoned the piece and repeatedly re-downloads from the same bad peer.

- **Mitigation**: Track block-level provenance, immediately disconnect and ban peers that fail verification twice, or use per-block Merkle proofs (BEP 52) so bad blocks are rejected in 16 KiB increments.

### 2. Tracker / Directory Overload on Deploy Spikes

When 10,000 Kubernetes nodes pull a new container image simultaneously, all 10,000 nodes hit the directory at `t=0` ("thundering herd").

- **Mitigation**: Return randomized peer subsets (capped at 30–50 peers per response), enforce jittered announce intervals (`min_interval`), and enable PEX/DHT so the swarm becomes self-sustaining after the initial bootstrap.

### 3. Symmetric NAT Deadlocks

In enterprise or mobile carrier networks using CGNAT with symmetric port allocation, two peers behind separate CGNATs cannot punch UDP holes to each other. If no public seeders or relay nodes exist, the swarm stalls at 0% despite dozens of listed peers.

### 4. Missing-Piece Deadlock ("99.9% Stuck")

If the sole initial seeder disconnects before at least one complete copy of every piece exists across the remaining leechers, all remaining peers converge on the same 99.9% completion and stall forever. Production artifact distribution systems keep at least two pinned origin seeders online until swarm replication factor exceeds a safe threshold.
