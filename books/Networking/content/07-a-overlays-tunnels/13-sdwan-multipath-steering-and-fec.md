---
title: '13. SD-WAN, Multi-Path Steering, and Forward Error Correction'
---

# SD-WAN, Multi-Path Steering, and Forward Error Correction

Traditional branch routing treats WAN circuits as active/standby pairs: an MPLS line carries production traffic while a broadband or 5G link sits idle until BGP or an IP SLA dead-timer expires—often taking 10 to 30 seconds to fail over. **SD-WAN (Software-Defined WAN)** turns heterogeneous transports (fiber broadband, DIA, MPLS, 5G/LTE, LEO satellite) into a single virtual overlay fabric by building encrypted tunnels across every available underlay link, continuously probing per-path quality, and steering applications dynamically on a per-flow or per-packet basis.

![SD-WAN edge steering flows across dual WAN links using per-packet latency probes and XOR forward error correction parity blocks.](../../images/diagram-net-sdwan-multipath-fec.svg)

## Underlay Probing and SLA Telemetry

Static routing reacts only to link-down events. In real WANs, links rarely fail cleanly; they brown out with 2% packet loss, bufferbloat jitter spikes, or asymmetric congestion. SD-WAN edges detect brownouts within sub-second windows using bidirectional active probes (typically BFD over each IPsec/WireGuard tunnel or lightweight UDP echo probes at 10–100 ms intervals) combined with passive inline sequence-number tracking.

Each tunnel path tracks four rolling metrics:

- **One-way / Round-Trip Latency (RTT)**: Measured via probe timestamps; detects path rerouting or queue buildup.
- **Jitter (RFC 3550 inter-arrival variance)**: Critical for voice/video; high jitter forces large jitter buffers and choppy audio even when average RTT looks acceptable.
- **Packet Loss (%)**: Computed over sliding windows (for example, last 100 packets or 1 second) to trigger path steering or FEC before TCP collapses its congestion window.
- **Effective Throughput / Headroom**: Estimated from interface shaping rates or TCP BBR-style pacing feedback.

> [!IMPORTANT]
> Always separate **control-plane tunnel liveness** (BFD dead-timer, e.g. `3 × 300 ms = 900 ms`) from **SLA brownout steering**. If you tear down a BGP/overlay adjacency on transient packet loss, you trigger route churn across the entire hub-and-spoke mesh. Keep the tunnel up and simply shift the forwarding preference away from the degraded path.

## Multi-Path Steering Strategies

Once the SD-WAN edge has live SLA metrics for WAN-1 (e.g., DIA fiber) and WAN-2 (e.g., 5G/broadband), it applies application-aware steering policies based on L7 DPI / first-packet classification or DSCP markings:

| Traffic Class | Steering Mode | Behavior |
| :--- | :--- | :--- |
| Real-time Voice / Video | **Packet Duplication** or **FEC + Lowest-Jitter** | Sends identical packets on both WAN-1 and WAN-2 (zero failover loss), or steers to the lowest-jitter link with parity recovery. |
| Interactive SaaS / SSH / RDP | **Dynamic SLA Steering** | Pins each flow to the best-scoring link; migrates to WAN-2 mid-flow if WAN-1 breaches latency/loss thresholds. |
| Bulk Backup / Replication | **Weighted Per-Flow ECMP** | Spreads flows across both links proportionally to available bandwidth to aggregate capacity. |

### Per-Flow vs. Per-Packet Steering

Per-flow hashing (5-tuple hash) preserves packet ordering inside a TCP stream, preventing spurious duplicate ACKs and fast-retransmit halving of `cwnd`. Per-packet load balancing across two links with different latencies (for example, 15 ms fiber + 45 ms 5G) scrambles packet arrival order, causing TCP receivers to report out-of-order segments and throttling throughput unless the receiving SD-WAN edge runs a **resequencing buffer** (at the cost of adding the latency delta to every packet).

## Forward Error Correction (FEC) for Lossy Links

Retransmission (ARQ) works for bulk TCP, but for real-time RTP media or high-BDP (Bandwidth-Delay Product) links, waiting a full RTT for a retransmission is too slow. **Forward Error Correction (FEC)** trades a small amount of extra bandwidth for zero-RTT packet recovery by transmitting redundant parity packets alongside data packets.

In a simple **XOR block code** with block size $k$ (for example, $k = 4$):

- The sender transmits 4 original packets: $P_1, P_2, P_3, P_4$.
- The sender computes a single parity packet $R = P_1 \oplus P_2 \oplus P_3 \oplus P_4$ (padding shorter packets with zeros to the block's max length) and transmits $R$ on the wire (25% bandwidth overhead).
- If any **one** packet in the block is lost (say $P_2$), the receiver reconstructs it immediately without retransmission: $P_2 = P_1 \oplus R \oplus P_3 \oplus P_4$.

For bursty wireless or satellite links where multiple consecutive packets drop, production SD-WAN appliances use **Reed-Solomon** or **interleaved XOR** matrices so that a burst of $m$ lost packets across a block can be recovered as long as any $k$ of $k+m$ packets arrive.

### Runnable XOR FEC Demonstration

The Python script below demonstrates an exact $(k=4, 1)$ XOR FEC encoder/decoder recovering a lost packet without retransmission:

```python
#!/usr/bin/env python3
"""Demonstrate (4, 1) XOR Forward Error Correction packet recovery."""


def xor_bytes(packets: list[bytes]) -> bytes:
    max_len = max(len(p) for p in packets)
    padded = [p.ljust(max_len, b"\x00") for p in packets]
    result = bytearray(max_len)
    for pkt in padded:
        for i, b in enumerate(pkt):
            result[i] ^= b
    return bytes(result)


def main() -> None:
    originals = [
        b"seq=1:voice-frame-alpha",
        b"seq=2:voice-frame-bravo",
        b"seq=3:voice-frame-charlie",
        b"seq=4:voice-frame-delta",
    ]
    lengths = [len(p) for p in originals]
    parity = xor_bytes(originals)

    # Simulate loss of packet index 1 (originals[1]) on the WAN
    received = [originals[0], originals[2], originals[3], parity]
    recovered_padded = xor_bytes(received)
    recovered = recovered_padded[: lengths[1]]

    assert recovered == originals[1], "FEC recovery failed"
    print(f"Lost packet recovered via XOR parity: {recovered.decode()}")


if __name__ == "__main__":
    main()
```

```bash
python3 xor_fec_demo.py
```

```text
Lost packet recovered via XOR parity: seq=2:voice-frame-bravo
```

## Adaptive FEC and Failure Modes

Enabling static FEC everywhere wastes 20–25% of WAN capacity on clean fiber links and can *worsen* congestion if the link is already saturated—adding parity packets to an over-subscribed queue increases bufferbloat and drops both data and parity packets.

Modern SD-WAN edges apply **adaptive FEC**:

- Keep FEC disabled (`0%` overhead) while measured loss is `< 0.5%`.
- Engage `1:4` or `1:5` FEC automatically when loss crosses `0.5%–3%` on voice/video/interactive classes, and disable it or steer away if the link enters severe congestion (`> 5%` loss + rising RTT).
- **Packet duplication** (`1:1` across two independent WANs) is reserved strictly for critical low-bandwidth flows (VoIP signaling/media, financial order entry) because it doubles egress bandwidth consumption.

> [!CAUTION]
> **MTU and fragmentation with FEC + IPsec**: Adding an SD-WAN overlay header (IPsec ESP + UDP encapsulation) plus a 4–8 byte FEC sequence header shrinks the usable inner MTU to roughly **1360–1400 bytes**. Always clamp TCP MSS (`ip tcp adjust-mss 1360` or `nftables tcp option maxseg size set rt mtu`) on the branch LAN-to-WAN boundary; otherwise outer UDP/ESP fragmentation will double packet loss rates under FEC.
