---
title: 'MPLS Label Switching: Label Stacks, LDP, PHP and SR-MPLS on Linux'
---

# MPLS Label Switching: Label Stacks, LDP, PHP and SR-MPLS on Linux

**Multiprotocol Label Switching (MPLS)** decouples forwarding from IP longest-prefix matching. Instead of parsing a 20-byte IPv4 or 40-byte IPv6 header and walking a routing trie at every core router, the ingress edge router classifies the packet once and pushes one or more fixed **4-byte (32-bit) MPLS labels** between the Layer 2 header and the IP header (EtherType `0x8847` for unicast). Core routers forward strictly on the top 20-bit label via an $O(1)$ exact-match table lookup.

## The 32-Bit MPLS Shim Header and Label Stack

An MPLS label is 32 bits wide:

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                Label                  | TC  |S|       TTL     |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

- **Label (20 bits)**: Forwarding identifier (`0–15` are reserved special-purpose labels; `16–1048575` are usable).
- **TC (Traffic Class, 3 bits)**: Formerly EXP; carries QoS/DSCP marking for per-hop queuing.
- **S (Bottom of Stack, 1 bit)**: `1` if this is the last label before the payload (IPv4/IPv6/Ethernet), `0` if another label follows.
- **TTL (8 bits)**: Decremented at each label-switching hop to prevent forwarding loops.

MPLS supports arbitrary **label stacks**. A typical BGP/MPLS L3VPN packet carries **two labels**:
1. **Top (Transport) Label**: Identifies the egress **Provider Edge (PE)** router's loopback across the core.
2. **Bottom (Service) Label**: (`S=1`) Identifies the specific customer **VRF** on that egress PE.

### The Three Label Operations: Push, Swap, Pop

- **Push (Ingress LER — Label Edge Router)**: Receives an unlabeled IP packet, pushes one or more MPLS labels, and transmits with EtherType `0x8847`.
- **Swap (Transit LSR — Label Switch Router)**: Reads the top label, replaces it with the next-hop's advertised label, decrements TTL, and forwards. Never inspects the IP payload.
- **Pop (Egress LER / Penultimate Hop)**: Strips the top label. If `S=1`, the router exposes the inner IP packet and performs a normal IP/VRF lookup.

## Label Distribution: LDP vs. Segment Routing (SR-MPLS)

Core routers must agree on which label corresponds to which Forwarding Equivalence Class (FEC, typically a PE router's `/32` loopback).

### LDP (Label Distribution Protocol)

Historically, routers ran **LDP (RFC 5036)** alongside an IGP (OSPF or IS-IS). Each router allocates a local label per IGP prefix and advertises it to LDP neighbors over TCP/646. While simple, LDP adds a separate state machine that must stay synchronized with IGP (requiring LDP-IGP sync to avoid blackholes during link recovery).

### SR-MPLS (Segment Routing over MPLS)

In 2025–2026 service provider and data center cores, **SR-MPLS** has largely replaced LDP. Instead of running a separate label protocol, **IS-IS or OSPF itself** advertises each node's **Node-SID** (an index into the **Segment Routing Global Block, SRGB**, typically `16000–23999`).

If Node R4 has Node-SID index `4` and every router uses SRGB `16000–23999`, every router in the domain deterministically computes R4's transport label as `16000 + 4 = 16004`—with **zero LDP sessions** and **zero per-FEC label signaling overhead**. Traffic engineering (TI-LFA fast reroute and explicit paths) is achieved simply by pushing an ordered stack of Adjacency-SIDs and Node-SIDs at the ingress router.

## Penultimate Hop Popping (PHP)

Without **Penultimate Hop Popping (PHP)**, the egress PE router would have to perform **two** lookups for every arriving packet:
1. Pop the transport label (L3VPN/IP lookup #1).
2. Look up the inner service label or inner IP destination (lookup #2).

PHP eliminates the wasted first lookup: the egress PE advertises **Implicit Null (Label `3`)** to its immediate upstream neighbor (the *penultimate* P router). When the penultimate router sees outgoing label `3`, it **pops** the transport label *before* forwarding the packet to the egress PE. The egress PE receives either the bare service label (for L3VPN) or the bare IP packet, requiring only a single lookup.

> [!NOTE]
> Label `0` (**Explicit Null**) is used instead of Implicit Null (`3`) when you need to preserve the **TC (QoS)** bits on the transport label all the way to the egress PE. With Explicit Null, the penultimate router swaps to Label `0` (keeping the TC bits intact) rather than popping.

## Hands-On: MPLS Forwarding on Linux (`mpls_router`)

Linux includes a full in-kernel MPLS data plane (`mpls_router`, `mpls_iptunnel`). The script below builds a 3-router chain (`r1 -> r2 -> r3`) using network namespaces to demonstrate **Push** on `r1`, **Swap** on `r2`, and **Pop** on `r3`.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Requires kernel modules: mpls_router, mpls_iptunnel
modprobe mpls_router mpls_iptunnel

cleanup() {
  for ns in r1 r2 r3; do ip netns del "$ns" 2>/dev/null || true; done
}
trap cleanup EXIT

for ns in r1 r2 r3; do
  ip netns add "$ns"
  ip -n "$ns" link set lo up
  ip netns exec "$ns" sysctl -qw net.mpls.platform_labels=1048575
  ip netns exec "$ns" sysctl -qw net.ipv4.ip_forward=1
done

# Links: r1 (10.0.12.1) <-> r2 (10.0.12.2) | r2 (10.0.23.2) <-> r3 (10.0.23.3)
ip link add veth12 type veth peer name veth21
ip link add veth23 type veth peer name veth32
ip link set veth12 netns r1; ip link set veth21 netns r2
ip link set veth23 netns r2; ip link set veth32 netns r3

ip -n r1 addr add 10.0.12.1/24 dev veth12; ip -n r1 link set veth12 up
ip -n r2 addr add 10.0.12.2/24 dev veth21; ip -n r2 link set veth21 up
ip -n r2 addr add 10.0.23.2/24 dev veth23; ip -n r2 link set veth23 up
ip -n r3 addr add 10.0.23.3/24 dev veth32; ip -n r3 link set veth32 up

# Enable MPLS input on transit/egress interfaces
for pair in "r2 veth21" "r2 veth23" "r3 veth32"; do
  read -r ns dev <<< "$pair"
  ip netns exec "$ns" sysctl -qw "net.mpls.conf.${dev}.input=1"
done

# Destination loopback on r3: 10.3.3.3/32, plus return route on r3
ip -n r3 addr add 10.3.3.3/32 dev lo
ip -n r3 route add 10.0.12.0/24 via 10.0.23.2

# 1. r1 (Ingress LER): Push label 100 toward r2 for 10.3.3.3/32
ip -n r1 route add 10.3.3.3/32 encap mpls 100 via inet 10.0.12.2 dev veth12

# 2. r2 (Transit LSR): Swap incoming label 100 -> outgoing label 200 toward r3
ip -n r2 -f mpls route add 100 as 200 via inet 10.0.23.3 dev veth23

# 3. r3 (Egress LER): Pop label 200 and deliver to lo (table main)
ip -n r3 -f mpls route add 200 dev lo

# Verify MPLS encapsulation on the wire (EtherType 0x8847)
ip netns exec r2 tcpdump -ni veth21 -c 2 mpls &
PID=$!
sleep 0.5
ip netns exec r1 ping -c 1 10.3.3.3
wait $PID
```

Every `tcpdump` line on `veth21` shows `MPLS (label 100, tc 0, [S], ttl 64)` wrapping the ICMP Echo Request. Meanwhile, `r2` has **no IP route** for `10.3.3.3/32` at all—confirming pure label switching in the core.

## Failure Modes

1. **`net.mpls.conf.<iface>.input=0` (Default on Linux)**: By default, Linux drops every incoming EtherType `0x8847` frame on an interface unless `net.mpls.conf.<iface>.input=1` is explicitly enabled. Always configure this sysctl on every MPLS-facing interface (and `all.input` does *not* automatically enable existing interfaces).
2. **MTU Exceeded by Label Stack**: Each MPLS label adds 4 bytes. A 3-label SR-MPLS + L3VPN stack adds 12 bytes, causing 1500-byte IP packets to become 1512-byte Ethernet frames (`baby giants`). Underlay switches that do not allow at least 1520–1600+ byte L2 MTU silently drop labeled frames with `oversize` errors.
3. **Silent MPLS Blackhole During IGP Convergence**: Without LDP-IGP synchronization or SR-MPLS TI-LFA, an IP link may come up and attract traffic before LDP finishes exchanging label bindings, causing transient blackholes.
