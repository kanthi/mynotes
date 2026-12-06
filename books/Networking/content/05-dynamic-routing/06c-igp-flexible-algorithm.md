---
title: 'IGP Flexible Algorithm (RFC 9350): Constraint Planes Without RSVP-TE'
---

# IGP Flexible Algorithm (RFC 9350): Constraint Planes Without RSVP-TE

Traditional IP/MPLS networks compute a single Shortest Path First (SPF) tree per topology using one additive metric—typically IGP cost. To steer latency-sensitive traffic onto a low-delay path or isolate traffic onto a hardware-encrypted plane, operators historically deployed **RSVP-TE** tunnels or **SR-TE** explicit policies. RSVP-TE requires per-tunnel soft state on every transit router and complex auto-bandwidth management, while per-flow SR-TE policies require a central Path Computation Element (PCE) to push explicit label stacks to ingress routers.

**IGP Flexible Algorithm (Flex-Algo, RFC 9350)** solves this inside the IGP itself. It lets routers compute up to 128 independent, loop-free constraint-based SPF topologies (algorithms `128` through `255`) using existing IS-IS or OSPF flooding—with zero RSVP-TE signaling, zero per-flow state in the core, and native [TI-LFA](06b-ti-lfa-repair-lists-sr-mpls.md) protection per plane.

## How Flex-Algo Works: FAD, Participation, and Calculation

A Flexible Algorithm instance is identified by an 8-bit **Algorithm ID** in the range `128–255` (algorithms `0` and `1` are reserved for standard SPF and Strict SPF). Each Flex-Algo $K$ is defined by three components:

1. **Metric Type**:
   - `0`: Standard IGP metric
   - `1`: Min Unidirectional Link Delay (RFC 8570 / RFC 7471)
   - `2`: Traffic Engineering (TE) Default Metric
2. **Calculation Type**: `0` (standard Dijkstra SPF) or `1` (Strict SPF).
3. **Constraints**:
   - **Include-Any** (admin-group / affinity bits: link must have at least one matching bit)
   - **Include-All** (link must have all specified bits)
   - **Exclude-Any** (link must have none of the specified bits)
   - **Exclude-SRLG** (optional in newer extensions)

### The Flexible Algorithm Definition (FAD)

To guarantee that every router in the plane computes the exact same graph—preventing routing loops—every node participating in Flex-Algo $K$ must agree on the exact **Flexible Algorithm Definition (FAD)**.

- **Advertisement**: Selected routers (typically redundant route reflectors or core nodes) advertise the FAD in an IS-IS Router Capability TLV (TLV 242, Sub-TLV 26) or OSPF Router Information LSA (FAD TLV).
- **Election Rule**: If multiple routers advertise a FAD for the same Algorithm $K$, every router independently selects the FAD advertised by the router with the **highest priority** (0–255). Ties are broken by the **highest System ID** (IS-IS) or **Router ID** (OSPF).
- **Participation**: A router only participates in Flex-Algo $K$ if it advertises the **SR-Algorithm Sub-TLV** containing $K$ *and* has a valid, winning FAD for $K$.

### Topology Pruning and SPF Execution

When computing the SPF for Flex-Algo $K$, a router builds a pruned subgraph $G_K$:

1. **Node Pruning**: Remove any router that does not advertise participation in Flex-Algo $K$.
2. **Link Pruning**: Remove any link that violates the FAD's `Exclude-Any`, `Include-Any`, or `Include-All` affinity rules, or lacks the metric type required by the FAD (e.g., if Metric Type is `1` and the link has no Min Unidirectional Link Delay advertised, the link is excluded from $G_K$ unless fallback is explicitly configured—per RFC 9350, missing delay excludes the link).
3. **SPF**: Run Dijkstra on $G_K$ using the FAD's specified metric type.

```text
Physical Topology:
           delay=2ms, green              delay=2ms, green
  [PE1] --------------------- [P1] --------------------- [PE2]
    |                          |                           |
    | delay=15ms, blue         | delay=20ms, red           | delay=15ms, blue
    |                          |                           |
  [P2] ---------------------- [P3] ---------------------- [P4]
           delay=15ms, blue              delay=15ms, blue

Flex-Algo 128 (Low-Latency Plane):
  Metric = Min-Delay, Exclude = red
  Graph G_128 uses PE1 -> P1 -> PE2 (cost 4ms).

Flex-Algo 129 (Bulk / Blue Plane):
  Metric = IGP, Include-Any = blue
  Graph G_129 prunes P1 and green links; uses PE1 -> P2 -> P3 -> P4 -> PE2.
```

> [!CAUTION]
> **Asymmetric Metric and FAD Mismatch Loops**: If Router A and Router B compute Flex-Algo 128 using different FADs, RFC 9350's priority/System-ID tie-breaker ensures both pick the *same* winning FAD—provided both receive the same LSAs/LSPs. However, if a router is configured with a *different* Flex-Algo definition locally without advertising it, or if an Area Border Router (ABR) / L1-L2 router fails to propagate FADs across level/area boundaries, traffic loops or drops immediately.

## Data-Plane Binding: SR-MPLS vs. SRv6

Flex-Algo is strictly a **control-plane** topology computation mechanism. To steer packets onto Flex-Algo $K$'s forwarding table, the data plane binds a distinct identifier to each algorithm:

- **SR-MPLS**: Each router advertises a **Prefix-SID** per algorithm for its loopback. For example, Loopback `10.0.0.1/32` gets:
  - Algo `0`: Prefix-SID index `1` (label `16001`)
  - Algo `128`: Prefix-SID index `1001` (label `17001`)
  - Algo `129`: Prefix-SID index `2001` (label `18001`)
  Every transit router installs separate MPLS LFIB entries for `17001` (pointing out the Algo 128 next-hop) and `18001` (pointing out the Algo 129 next-hop).
- **SRv6**: Each router allocates a distinct **SRv6 Locator** per Flex-Algo (e.g., `2001:db8:128:1::/64` for Algo 128, `2001:db8:129:1::/64` for Algo 129). Transit routers simply perform longest-prefix-match IPv6 routing on the destination locator.

### Steering Services onto Flex-Algo Planes with BGP Color

In production, BGP services (L3VPN, EVPN, IPv4/IPv6 Unicast) steer traffic onto a specific Flex-Algo plane using **BGP Color Extended Communities** (RFC 9012) and **Automated Steering**:

1. Egress PE2 attaches `Color:128` to a low-latency VRF route and sets BGP Next-Hop to `10.0.0.2`.
2. Ingress PE1 has an **SR-TE On-Demand Next-Hop (ODN)** template mapping `Color:128` to a single-SID SR policy that resolves `10.0.0.2` via **Flex-Algo 128** (pushing label `17002` under the VPN service label).
3. No PCE, no per-tunnel RSVP signaling, and full ECMP across all equal-cost links in $G_{128}$.

## Production Configuration Example (Cisco IOS-XR & IS-IS)

Below is a complete, production-grade IOS-XR configuration defining **Flex-Algo 128** (minimum link delay, excluding `MAINT` links) and **Flex-Algo 129** (IGP metric, `BLUE` plane only):

```text
affinity-map
 name MAINT bit-position 0
 name BLUE  bit-position 1
!
router isis CORE
 is-type level-2-only
 net 49.0001.0000.0000.0001.00
 !
 ! Define and advertise FADs (typically on 2-3 core/RR nodes)
 flex-algo 128
  metric-type delay
  priority 200
  affinity exclude-any MAINT
  advertise-definition
 !
 flex-algo 129
  priority 200
  affinity include-any BLUE
  advertise-definition
 !
 address-family ipv4 unicast
  metric-style wide
  segment-routing mpls
 !
 interface Loopback0
  passive
  address-family ipv4 unicast
   prefix-sid index 1
   prefix-sid algorithm 128 index 1001
   prefix-sid algorithm 129 index 2001
 !
 interface HundredGigE0/0/0/0
  point-to-point
  affinity flex-algo BLUE
  address-family ipv4 unicast
   fast-reroute per-prefix
   fast-reroute per-prefix ti-lfa
  !
  performance-measurement
   delay-measurement
```

> [!TIP]
> **Dampen Dynamic Delay Metrics**: When using `metric-type delay` with TWAMP/STAMP active probing (`performance-measurement delay-measurement`), configure advertisement thresholds (e.g., advertise only when delay changes by $\ge 20\%$ or $\ge 500\,\mu\text{s}$) and periodic timers. Without hysteresis, sub-millisecond optical jitter triggers continuous IS-IS LSP flooding and constant SPF churn across the entire domain.

## Failure Modes and Operational Traps

| Failure Mode | Symptom | Root Cause | Prevention |
| :--- | :--- | :--- | :--- |
| **Disconnected Algo Graph** | Unreachable Prefix-SIDs in Flex-Algo `128` while Algo `0` is healthy | Link lacks `delay` advertisement or required `include-any` affinity, partitioning $G_{128}$ | Monitor `show isis flex-algo 128` neighbor/link count; ensure TWAMP is enabled on *all* candidate links |
| **Prefix-SID Index Collision** | Traffic blackholed or misrouted between planes | Operator assigned the same Prefix-SID index to Loopback0 in Algo 0 and Algo 128 | Partition SID index ranges strictly (e.g., `0–999` Algo 0, `1000–1999` Algo 128, `2000–2999` Algo 129) |
| **TI-LFA Fallback Gap** | Packet loss > 50ms on link failure in Flex-Algo 128 | A Flex-Algo 128 link fails, and the only backup path uses a link excluded by `exclude-any` | Remember TI-LFA for Algo $K$ runs *only* inside $G_K$; ensure every Flex-Algo plane has physical ring/mesh redundancy |
| **Inter-Area FAD Loss** | Remote area prefixes missing in Flex-Algo 128 | ABR redistributes prefixes across L1/L2 or OSPF areas without propagating FAD or Algo-specific Prefix-SIDs | Configure `propagate` on ABRs or keep Flex-Algo within a single L2 / Area 0 backbone |

## Verification Checklist

1. Confirm winning FAD consistency across all routers: `show isis flex-algo 128` must display the exact same `Winner`, `Metric Type`, and `Exclude/Include` bitmasks on every node.
2. Verify link inclusion: confirm every expected transit interface appears in the Flex-Algo topology table with a valid non-zero delay or IGP metric.
3. Verify forwarding separation: inspect the MPLS LFIB (`show mpls forwarding`) to confirm Algo `0` and Algo `128` Prefix-SIDs resolve to different outgoing interfaces when their constrained paths diverge.
