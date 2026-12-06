---
title: 'Underlay Design Choices: eBGP, OSPF or IS-IS Under a Clos Fabric'
---

# Underlay Design Choices: eBGP, OSPF or IS-IS Under a Clos Fabric

The underlay of a Clos fabric has one job: provide fast-converging, loop-free, equal-cost multi-path (ECMP) IP reachability between leaf VTEP loopbacks and border routers. Unlike campus or WAN cores, a data center Clos has regular bipartite symmetry, dense point-to-point links, and strict fault-isolation requirements. Choosing between eBGP, OSPF, and IS-IS determines your failure blast radius, automation surface, convergence behavior, and operational tooling.

## Comparing Underlay Protocols at Scale

| Dimension | eBGP (RFC 7938 / RFC 8950) | OSPF (OSPFv2 / OSPFv3) | IS-IS (L2 Single-Area) |
| :--- | :--- | :--- | :--- |
| **Failure Blast Radius** | Hop-by-hop TCP state; bad policy or prefix limit stops at ASN boundary | Link-state flooding across Area 0; malformed LSA or SPF churn hits all nodes in area | Link-state flooding across Level-2; isolated from IPv4/IPv6 addressing |
| **IPv4 / IPv6 Independence** | Single BGP session carries IPv4 + IPv6 + EVPN via MP-BGP | Separate protocols (OSPFv2 for IPv4, OSPFv3 for IPv6) unless OSPFv3 AF is used | Multi-topology (RFC 5120) carries IPv4 and IPv6 in one TLV-extensible protocol |
| **Unnumbered Links** | Native via RFC 8950 (IPv6 link-local + RA) | Point-to-point unnumbered (`ip unnumbered lo0`) supported | Native (CLNS operates over Layer 2 without IPv4/IPv6 interface addresses) |
| **Policy & Traffic Control** | Granular per-neighbor import/export policies, communities, `as-path` | No per-hop filtering inside an area; only at ABR/ASBR | No per-hop filtering inside a level; only at L1/L2 boundary |
| **ECMP & Convergence** | `maximum-paths`, BFD, BGP `dampening` / graceful shutdown | Sub-second SPF + iSPF + LFA/TI-LFA | Sub-second SPF + PRC + TI-LFA |
| **Operational Complexity** | Higher initial ASN/policy design; unified with EVPN overlay | Familiar to enterprise teams; Area 0 scaling limits at >500 nodes | Clean separation of underlay (IS-IS) and overlay (iBGP EVPN) |

## eBGP Underlay (RFC 7938 Architecture)

RFC 7938 standardized eBGP as the hyperscale Clos underlay. Each leaf (or ToR pair) receives a unique private 2-byte or 4-byte ASN (`65101`, `65102`, ...), while all spines share a single ASN (`65000`) per pod or tier.

### Why eBGP Dominates Hyperscale and Cloud Fabrics

1. **Deterministic fault isolation**: Every leaf-spine link is an eBGP boundary. You can enforce `maximum-prefix` limits per peer and filter leaked host routes before they propagate.
2. **Unified protocol stack**: If your overlay is BGP EVPN, using eBGP for the underlay eliminates running a separate IGP daemon (`ospfd` or `isisd`).
3. **Path hunting mitigation**: With proper ASN allocation—unique ASNs per leaf, shared ASN per spine tier, and unique ASNs per super-spine tier—BGP path hunting is bounded because spines reject routes containing their own ASN.

### Path Hunting Trap in eBGP Clos

When a leaf loses its local uplink or a prefix is withdrawn, a spine that still hears the prefix from another spine (or via a misconfigured leaf) can briefly bounce traffic back down. Prevent this with two strict rules:

- **Never** share the same ASN across different tiers (leaves and spines must never share an ASN).
- **Never** enable `allowas-in` on spines. Only enable `as-path multipath-relax` on leaves and spines when leaves use distinct ASNs.

```text
# FRR eBGP underlay snippet on a spine (ASN 65000)
router bgp 65000
 bgp router-id 10.255.0.1
 bgp bestpath as-path multipath-relax
 neighbor LEAVES peer-group
 neighbor LEAVES remote-as external
 neighbor LEAVES timers 3 9
 neighbor LEAVES capability extended-nexthop
 neighbor swp1 interface peer-group LEAVES
 neighbor swp2 interface peer-group LEAVES
 !
 address-family ipv4 unicast
  maximum-paths 64
  neighbor LEAVES prefix-list LOOPBACKS-ONLY in
  neighbor LEAVES maximum-prefix 1000 80
 exit-address-family
```

## OSPF Underlay

OSPFv2 remains common in smaller enterprise fabrics (under 100–200 switches) where operations teams already standardize on OSPF and run iBGP EVPN with spine route-reflectors for the overlay.

### Operational Guardrails for OSPF in a Clos

- **Force `network point-to-point`** on every leaf-spine link. Leaving Ethernet interfaces in `broadcast` mode triggers DR/BDR elections on every point-to-point link, slowing adjacency formation and inflating LSA Type-2 overhead.
- **Keep all fabric links in Area 0** until node count forces multi-area segmentation. Multi-area OSPF in a symmetric Clos adds ABR complexity without improving ECMP.
- **Use `passive-interface default`** and explicitly enable OSPF only on fabric uplinks so host-facing ports never form rogue adjacencies.
- **Tune SPF and LSA throttling** (`timers throttle spf 50 200 5000`) to avoid multi-second convergence stalls during simultaneous link flaps.

```text
# FRR OSPFv2 underlay snippet on a leaf
router ospf
 ospf router-id 10.255.1.1
 passive-interface default
 no passive-interface eth1
 no passive-interface eth2
 timers throttle spf 50 200 5000
!
interface eth1
 ip ospf network point-to-point
 ip ospf bfd
!
interface eth2
 ip ospf network point-to-point
 ip ospf bfd
```

## IS-IS Underlay

IS-IS is the preferred link-state IGP for large-scale service-provider and enterprise EVPN fabrics (especially 3-stage and 5-stage Clos topologies where teams want strict separation between underlay reachability and overlay BGP).

### Why IS-IS Outperforms OSPF in Large Fabrics

1. **IP-independent transport**: IS-IS runs directly over Layer 2 (CLNS), meaning an IPv4 misconfiguration on an interface does not tear down the underlay adjacency.
2. **TLV extensibility**: Supporting IPv6, Segment Routing (SR-MPLS / SRv6), and multi-topology routing requires adding TLVs rather than deploying a second protocol daemon.
3. **Partial Route Calculation (PRC)**: When a leaf loopback or external prefix changes without a topology change, IS-IS runs PRC rather than a full SPF recalculation.
4. **Wide metrics (`metric-style wide`)**: Supports 24-bit link metrics and 32-bit administrative tags, avoiding OSPF's 16-bit cost ceiling on 100G/400G/800G links.

```text
# FRR IS-IS underlay snippet on a leaf
router isis FABRIC
 net 49.0001.0102.5500.1001.00
 is-type level-2-only
 metric-style wide
 lsp-gen-interval 50
 spf-interval 50
!
interface lo
 ip router isis FABRIC
 isis passive
!
interface eth1
 ip router isis FABRIC
 isis network point-to-point
 isis bfd
```

> [!WARNING]
> Always set `metric-style wide` and `is-type level-2-only` on all IS-IS Clos nodes. Leaving `level-1-2` enabled causes unnecessary Level-1/Level-2 LSP generation and suboptimal routing if any node is misconfigured with a different area ID.

## Production Selection Framework (2025–2026)

Use this decision matrix when greenfielding or refreshing a fabric:

- **Choose eBGP (with RFC 8950 unnumbered)** when building cloud-native, SONiC/FRR, or multi-vendor Clos fabrics, or when you want one protocol (`bgpd`) for both underlay and EVPN overlay.
- **Choose IS-IS + iBGP EVPN** when building large enterprise or carrier fabrics (>100 switches) that require Segment Routing (SRv6/SR-MPLS), strict underlay/overlay fate-sharing separation, or rapid LFA/TI-LFA protection.
- **Choose OSPFv2 + iBGP EVPN** only for small, single-vendor enterprise pods (<100 switches) where existing operational runbooks and monitoring pipelines are tightly coupled to OSPF.

## Failure-Mode Comparison During a Spine Reload

| Scenario | eBGP Underlay | OSPF / IS-IS Underlay |
| :--- | :--- | :--- |
| **Spine power loss (no graceful shutdown)** | BFD tears down sessions in ~150ms–900ms; BGP withdraws spine routes | BFD tears down IGP adjacency; SPF/PRC recomputes ECMP paths across remaining spines |
| **Planned spine maintenance** | Apply `graceful-shutdown` community (`65535:0`) or `max-metric` equivalent via route-map before draining | Set `overload-bit` (IS-IS) or `max-metric router-lsa` (OSPF) to drain transit traffic before reload |
| **Spine comes back before BGP/overlay converges** | Without `bgp graceful-restart` or route-map hold-down, spine may blackhole overlay traffic until EVPN converges | **Classic IGP blackhole**: IS-IS/OSPF brings up underlay links before iBGP EVPN finishes syncing; requires `overload-bit on-startup wait-for-bgp` or `max-metric router-lsa on-startup wait-for-bgp` |

> [!CAUTION]
> In IGP + iBGP EVPN designs, failing to configure `wait-for-bgp` (`overload-bit on-startup wait-for-bgp` in IS-IS or `max-metric router-lsa on-startup wait-for-bgp` in OSPF) causes transient traffic blackholing every time a spine or border leaf reboots.
