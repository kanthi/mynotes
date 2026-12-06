---
title: Clos Leaf-Spine
---

# Clos Leaf-Spine

Modern data centers replaced three-tier Spanning Tree topologies (access, aggregation, core) with **Clos leaf-spine fabrics** to eliminate blocked redundant links, bound east-west latency, and scale bandwidth predictably. Every leaf (Top-of-Rack, ToR) switch connects directly to every spine switch over Layer 3 routed links, creating a non-blocking or known-oversubscription fabric where all paths between any two racks are active simultaneously via **Equal-Cost Multi-Path (ECMP)** routing.

![Two-tier Clos leaf-spine underlay where every leaf connects to every spine with equal-cost multipath links.](../../images/diagram-leaf-spine.svg)

## Topology Properties and Hop Count

A standard 2-tier (folded 3-stage) Clos fabric consists of $L$ leaf switches and $S$ spine switches:

- **Every leaf connects to every spine** (full bipartite graph between leaves and spines). Leaves never connect directly to other leaves, and spines never connect directly to other spines.
- **Deterministic hop count**: Any host-to-host flow within the fabric traverses at most **leaf → spine → leaf** (3 switch hops), or 1 hop if both hosts share the same leaf.
- **Failure blast radius**: Losing a single spine reduces total bisection bandwidth by $1/S$ (for example, 25% with 4 spines) without disconnecting any rack.

### Oversubscription Ratio

Oversubscription measures the ratio of host-facing (southbound) bandwidth to spine-facing (northbound) bandwidth on a leaf switch. For a leaf with 48 × 25GbE server ports (1,200 Gbps) and 4 × 100GbE spine uplinks (400 Gbps):

$$\text{Oversubscription} = \frac{48 \times 25\text{ Gbps}}{4 \times 100\text{ Gbps}} = \frac{1200}{400} = 3:1$$

General-purpose compute clusters typically target **3:1** or **2:1** oversubscription, while AI/ML training and NVMe-over-Fabrics clusters target **1:1 (non-blocking)** using 400GbE/800GbE uplinks.

## Underlay Routing and ECMP Hashing

In a leaf-spine underlay, every leaf-to-spine link is a Layer 3 point-to-point routed link (either `/31` per RFC 3021, `/30`, or IPv6 link-local BGP unnumbered). Spanning Tree Protocol is completely absent from the fabric; loops are impossible at Layer 2 because L2 domains terminate at the leaf (or ride over a VXLAN/EVPN overlay).

When a leaf has $S$ equal-cost routes to a remote leaf's loopback `/32`, the ASIC selects an uplink per packet using a deterministic **5-tuple hash** over `(src_ip, dst_ip, protocol, src_port, dst_port)`:

- Hashing per flow (rather than round-robin per packet) prevents TCP out-of-order delivery.
- **Polarization**: If both leaf and spine hash using the exact same seed and tuple fields, traffic can cluster onto a subset of links. Production switches configure distinct hash seeds per tier (leaf vs. spine) or enable **Resilient Hashing** so that a single link failure only rehashes flows originally mapped to that link rather than reshuffling all $S$ buckets.
- **Elephant flows**: Long-lived high-bitrate flows (storage replication, RDMA, backups) have a single 5-tuple and cannot exceed the speed of a single spine uplink.

> [!WARNING]
> **VXLAN UDP source port entropy**: When carrying encapsulated VXLAN traffic across a Clos underlay, the outer IP and destination port (`4789/UDP`) are identical for every tenant flow between two VTEPs. Hardware VTEPs must hash the inner 5-tuple into the **outer UDP source port** (`49152–65535`); otherwise all tenant traffic between two racks pins to a single spine link.

## Routing Protocol Choices: eBGP vs. OSPF/IS-IS

Two underlay designs dominate 2025–2026 production Clos fabrics:

1. **eBGP Underlay (RFC 7938)**:
   - Each spine tier shares one ASN (e.g., `65000`), and each leaf gets a unique ASN (`65101`, `65102`, ...), or every leaf/spine pair uses **BGP Unnumbered** over IPv6 link-local RAs (RFC 5549 / RFC 8950) with zero per-link IP addressing.
   - Requires `ebgp-multipath` (`maximum-paths 64`) and `allowas-in` or distinct leaf ASNs so leaves accept routes reflected back through spines.
   - Naturally aligns with an EVPN-BGP overlay without running two separate routing protocols.
2. **IGP Underlay (OSPFv2/v3 or IS-IS)**:
   - All leaves and spines sit in a single flat area (OSPF Area `0.0.0.0` or IS-IS Level 2) with point-to-point network types (`ip ospf network point-to-point`) to skip DR/BDR election and speed up convergence.
   - Simpler to configure in small/medium fabrics, paired with an iBGP EVPN route-reflector overlay on the spines.

## Verifying ECMP in Linux / FRR

On a Linux host or FRR leaf switch, verify that all spine uplinks are installed as equal-cost nexthops in the kernel FIB:

```bash
# Inspect ECMP nexthops for a remote leaf loopback in the Linux kernel FIB
ip route show 10.255.0.12/32

# Example expected output with 2 spine uplinks:
# 10.255.0.12 proto bgp metric 20
#     nexthop via inet6 fe80::202:ff:fe00:1 dev eth1 weight 1
#     nexthop via inet6 fe80::202:ff:fe00:2 dev eth2 weight 1

# Verify multipath hashing policy (L3 vs L4 5-tuple hash on Linux)
sysctl net.ipv4.fib_multipath_hash_policy
```

Setting `net.ipv4.fib_multipath_hash_policy=1` on Linux-based leaf switches or routers enables L4 5-tuple ECMP hashing (instead of the default L3 src/dst IP-only hash), which is essential for spreading multi-connection traffic evenly across spines.
