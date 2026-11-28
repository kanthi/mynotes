---
title: '13. SD-WAN, Multi-Path Steering, and Forward Error Correction'
---

# SD-WAN, Multi-Path Steering, and Forward Error Correction

Traditional active/passive WAN failover waits for a circuit to go completely dark—often 10–30 seconds of BGP hold timers or static SLA tracking—before moving traffic. That leaves voice, video, and interactive SSH sessions suffering through 3% packet loss or 200 ms jitter on a "technically up" link. **SD-WAN** abstracts multiple heterogeneous underlays (MPLS, business fiber broadband, 5G/LTE, Starlink) into encrypted overlays, continuously measures per-path SLA health, and steers or protects flows dynamically.

![SD-WAN multipath application steering and XOR Forward Error Correction over dual WAN links](../../images/diagram-net-sdwan-multipath-fec.svg)

## Learning goals

By the end of this chapter you can:

- Separate SD-WAN **management**, **control (OMP/BGP overlay)**, and **data planes (IPsec/GRE tunnels)**
- Configure **continuous SLA probing** (BFD / TWAMP) with brownout thresholds and anti-flap dampening
- Choose between **per-flow application steering**, **packet duplication**, and **XOR / Reed-Solomon FEC** based on bandwidth vs. latency cost
- Budget tunnel **MTU overhead** (IPsec + outer IP + SD-WAN metadata) so TCP/QUIC apps do not silently fragment
- Reproduce and verify XOR FEC recovery and SLA brownout steering locally using `tc netem` and Python

## Control, Management, and Data-Plane Separation

Modern SD-WAN architectures decouple routing intelligence from packet forwarding:

```text
Management Plane (Orchestrator / vManage / Prisma)
   └── Intent policies, SLA profiles, templates, zero-touch onboarding (ZTP)

Control Plane (Overlay Controllers / Route Reflectors)
   └── Distributes reachability (TLOCs / next-hops), IPsec keys, and steering rules

Data Plane (Branch SD-WAN Edge <-> Hub / Cloud Edge)
   ├── Tunnel 1 (Fiber Broadband) -- BFD/TWAMP Probe: 18 ms RTT, 0.0% loss  [Voice / SSH]
   └── Tunnel 2 (5G / LTE)        -- BFD/TWAMP Probe: 65 ms RTT, 1.2% loss  [Bulk + FEC]
```

Each WAN interface on the branch edge builds encrypted overlay tunnels (typically **IPsec ESP** over UDP/4500 NAT-T or DTLS/QUIC) to regional hubs and peer branches. Unlike legacy DMVPN where routing only reacts to interface up/down or IGP hello loss, the SD-WAN edge maintains a live **path quality table** for every tunnel color (`biz-internet`, `mpls`, `lte`).

## Continuous SLA Probing and Brownout Mitigation

1. **Active Probing (BFD / TWAMP):** Edges exchange lightweight probe packets every 100–1000 ms to compute rolling **one-way/round-trip latency, jitter, and packet loss**.
2. **Brownout vs. Blackout Detection:**
   - **Blackout:** Consecutive probes drop (e.g., 3 × 300 ms = 900 ms) → tunnel marked `DOWN` and all flows move immediately.
   - **Brownout:** Tunnel remains `UP`, but rolling 5-second packet loss exceeds `1.0%` or jitter exceeds `30 ms` → only latency-sensitive classes (Voice `EF`, Video `AF41`) fail over to an alternate tunnel while bulk traffic (`BE`) stays put.
3. **Hysteresis and Hold-Down Timers:** Switching an active TCP/RTP flow back and forth every 2 seconds causes out-of-order packets and call glitches. Production SLA policies require **hold-down / dampen timers** (e.g., a recovered primary link must stay cleanly under threshold for 30–60 seconds before flows move back).

> [!WARNING]
> **Asymmetric steering trap:** If Branch A steers a flow onto Tunnel 2 (5G) because of outbound congestion, while Hub B still sends return packets down Tunnel 1 (Broadband), stateful firewalls or NAT bindings on the path may drop return traffic, and one-way SLA metrics diverge. Always coordinate symmetric path preference or embed path-selection metadata in tunnel headers when symmetric return paths are required.

## Application-Aware Steering, Duplication, and FEC

| Mechanism | How It Works | Bandwidth Overhead | Best Fit |
|---|---|---|---|
| **SLA-Based Per-Flow Steering** | First-packet DPI / DSCP classification pins a flow to the best compliant tunnel; re-pins only on SLA breach | 0% | General enterprise SaaS, SSH, RDP, bulk transfers |
| **Per-Packet Load Balancing** | Sprays packets across multiple tunnels + sequence numbers for reassembly | ~1–2% header overhead | Aggregating two slow DSL/LTE links into one high-throughput VPN |
| **Packet Duplication** | Clones every packet simultaneously onto 2+ independent tunnels; receiver deduplicates by sequence number | **100%** (2× bandwidth) | Ultra-critical low-bitrate flows: VoIP (`EF`), financial ticks, tele-operation |
| **Forward Error Correction (FEC)** | Emits $k$ data packets + $m$ parity packets (e.g., 4+1 XOR = 25% overhead, or Reed-Solomon for burst loss) | **15%–25%** | Lossy broadband/5G/satellite video conferencing where retransmission RTT is unacceptable |

### Why FEC Beats TCP Retransmission for Real-Time Media

TCP and QUIC recover lost packets via ARQ (retransmission), which adds at least **1 RTT** (plus jitter buffer inflation) and triggers congestion-window backoff. With **XOR FEC** over a 4-packet block (`4 data + 1 parity`), any single dropped packet in the block is mathematically reconstructed at the receiving SD-WAN edge using the remaining 3 data packets and the parity packet—delivering **zero retransmission delay**.

> [!TIP]
> Enable **adaptive FEC** rather than unconditional static FEC: activate FEC only when tunnel loss crosses ~0.5%–1% so you do not waste 20% WAN capacity during clean link conditions.

## Overlay MTU and TCP MSS Clamping

Every SD-WAN tunnel wraps the original user packet in outer headers:

```text
[Outer IP (20B)] + [UDP NAT-T (8B)] + [ESP Header+IV (16B)] + [SD-WAN Seq/Meta (8B)] + [ESP ICV/Pad (~18B)]
```

That adds **~65–75 bytes** on IPv4 (and ~20 bytes more on IPv6), shrinking an underlying 1500-byte Ethernet WAN MTU to roughly **1400–1420 bytes**. If you combine SD-WAN over LTE/PPPoE (`MTU 1492` or `1420`), inner 1500-byte packets will silently drop when `DF=1` unless you:

1. Set the tunnel interface MTU explicitly (e.g., `1380`–`1400`).
2. Clamp TCP `MSS` on transit SYN packets to `1340`–`1360` bytes at the SD-WAN edge.

## XOR FEC Recovery Lab & `tc netem` Brownout Simulation

Verify how a single XOR parity packet recovers any lost packet in a 4-packet FEC block without waiting for an RTT:

```python
packets = [b"pkt0-hdr", b"pkt1-voip", b"pkt2-voip", b"pkt3-end"]
# Compute byte-wise XOR parity across the 4-packet block
parity = bytes(a ^ b ^ c ^ d for a, b, c, d in zip(*packets))

# Simulate packet 2 dropped on a lossy 5G link -> reconstruct from {0, 1, 3, parity}
recovered_pkt2 = bytes(
    a ^ b ^ d ^ p for a, b, d, p in zip(packets[0], packets[1], packets[3], parity)
)
assert recovered_pkt2 == packets[2]
print("Recovered dropped packet via XOR FEC:", recovered_pkt2)
```

Simulate a WAN brownout on a Linux test interface (`veth-wan1`) using `tc netem` to verify SLA probe thresholds and failover timing:

```bash
# Inject 3% packet loss and 80ms +/- 25ms jitter on Tunnel 1
sudo tc qdisc add dev veth-wan1 root netem delay 80ms 25ms distribution normal loss 3%

# Observe probe degradation with mtr or sockperf
mtr -n -i 0.2 -c 50 10.255.0.1

# Clear impairment when finished
sudo tc qdisc del dev veth-wan1 root
```

## Related reading

- [Why Encapsulate](01-why-encapsulate.md)
- [Route-Based IPsec: XFRM Interfaces, VTI and eBGP Failover](02h-route-based-ipsec-vti-xfrm-with-bgp.md)
- [WireGuard and MTU: Where the 1420 Comes From, Padding, and Silent Fragmentation](02e-wireguard-mtu-and-fragmentation.md)
- [Service Mesh, mTLS, and SD-WAN Architecture](../07-d-dataplanes-and-traffic-delivery/04-service-mesh-mtls-and-sdwan.md)
