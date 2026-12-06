---
title: Multi-Area OSPF
---

# Multi-Area OSPF

OSPFv2 (IPv4, RFC 2328) and OSPFv3 (IPv6/multi-AF, RFC 5340) are link-state IGPs: every router in an area floods Link-State Advertisements (LSAs) describing its interfaces and neighbors, builds an identical Link-State Database (LSDB), and runs Dijkstra's Shortest Path First (SPF) algorithm independently. As an autonomous system grows past a few hundred routers or spans unstable WAN links, keeping every router in a single flat area causes frequent full-SPF recalculations and large LSDBs. **Multi-area OSPF** partitions the topology into a hierarchy centered on a mandatory backbone area.

## Area Hierarchy and Router Roles

Multi-area OSPF enforces a strict two-tier hub-and-spoke area topology:

- **Area 0 (`0.0.0.0`, Backbone Area)**: All non-backbone areas must connect directly to Area 0. Inter-area traffic between Area 1 and Area 2 must transit Area 0—OSPF forbids direct routing between two non-backbone areas to guarantee loop-free inter-area forwarding without running SPF across area boundaries.
- **Internal Router**: All interfaces belong to a single area; maintains one LSDB.
- **Area Border Router (ABR)**: Has interfaces in Area 0 and one or more non-backbone areas; maintains a separate LSDB per attached area and translates intra-area topology into inter-area summaries.
- **Autonomous System Boundary Router (ASBR)**: Injects external routes (BGP, static, connected) into OSPF via Type 5 (or Type 7 in NSSAs) LSAs.

> [!IMPORTANT]
> **Avoid Virtual Links in production**: If Area 0 becomes partitioned or a new non-backbone area cannot physically reach Area 0, OSPF defines Virtual Links (`area <transit> virtual-link <router-id>`) as an emergency bridge. Virtual links complicate convergence, cannot traverse stub areas, and are fragile under link flaps—use GRE/IPsec tunnels in Area 0 or redesign physical connectivity instead.

## LSA Types and Route Summarization

Each OSPF area isolates **Type 1 (Router)** and **Type 2 (Network)** LSAs. A link flap inside Area 1 triggers a full SPF run only on routers inside Area 1; ABRs simply withdraw or update a **Type 3 (Summary)** LSA into Area 0 without forcing other areas to rerun full SPF.

| LSA Type | Name | Flood Scope | Originator | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| Type 1 | Router LSA | Intra-area | Every router | Lists router's links, prefixes, and costs within its area. |
| Type 2 | Network LSA | Intra-area | DR (broadcast only) | Lists routers attached to a multi-access broadcast segment. |
| Type 3 | Summary LSA | Inter-area | ABR | Advertises summarized or individual prefixes from one area into another. |
| Type 4 | ASBR Summary | Inter-area | ABR | Advertises reachability to an ASBR's Router ID across areas. |
| Type 5 | External LSA | Domain-wide (except Stub/NSSA) | ASBR | Injects external routes into OSPF (E1 or E2 metric). |
| Type 7 | NSSA External | Intra-NSSA (translated to Type 5 at ABR) | ASBR in NSSA | Allows external redistribution inside a Not-So-Stubby Area. |

### Summarization at the ABR

By default, an ABR generates a separate Type 3 LSA for every `/24` or `/31` subnet in an area, which defeats the stability benefit of multi-area design. Configuring `area <id> range <prefix>` on the ABR collapses all member subnets into a single summary Type 3 LSA and installs a local `Null0` / `blackhole` discard route on the ABR to prevent routing loops for unassigned addresses within the summary block.

## Stub, Totally Stubby, and NSSA Areas

Edge areas with a single exit (or dual ABRs to Area 0) do not need thousands of external Type 5 LSAs or inter-area Type 3 LSAs:

- **Stub Area**: Blocks Type 4 and Type 5 LSAs. ABRs inject a single `0.0.0.0/0` Type 3 default route.
- **Totally Stubby Area** (`area <id> stub no-summary`): Blocks Type 3, Type 4, and Type 5 LSAs, leaving only intra-area Type 1/2 LSAs plus the ABR's `0.0.0.0/0` default.
- **Not-So-Stubby Area (NSSA)**: Blocks Type 5 LSAs from Area 0, but permits a local ASBR inside the area to originate **Type 7** external LSAs, which the ABR translates into Type 5 LSAs toward Area 0.

## Multi-Area FRR Configuration Example

The configuration below shows an ABR (`rtr-abr1`) bridging Area 0 (`10.0.0.0/24`) and Area 1 (`10.10.0.0/16` summarized from `/24` leaf subnets), using `point-to-point` network types to eliminate Type 2 LSAs and DR elections:

```text
! /etc/frr/frr.conf on ABR1
router ospf
 ospf router-id 10.255.0.1
 passive-interface default
 no passive-interface eth0
 no passive-interface eth1
 ! Summarize Area 1 prefixes into Area 0
 area 1 range 10.10.0.0/16
 !
interface eth0
 description Backbone link to Core (Area 0)
 ip ospf area 0.0.0.0
 ip ospf network point-to-point
 ip ospf bfd
!
interface eth1
 description Access aggregation link (Area 1)
 ip ospf area 0.0.0.1
 ip ospf network point-to-point
 ip ospf bfd
```

## Operational Failure Modes

1. **Discontiguous Area 0**: Splitting Area 0 across two islands separated by Area 1 causes ABRs to ignore Type 3 LSAs received from a non-backbone area when computing inter-area paths, resulting in silent blackholes.
2. **Area Type / Stub Flag Mismatch**: OSPF Hello packets encode the `E` (ExternalRoutingCapability) and `N` (NSSA) bits. If one router on a link is configured as `stub` and its peer is normal, the adjacency stays stuck in `DOWN` / `INIT` forever.
3. **MTU Mismatch**: Routers exchange `Database Description (DBD)` packets during `EXSTART`. If one side has jumbo frames (`MTU 9000`) and the other has `MTU 1500`, the adjacency stalls in `EXSTART` / `EXCHANGE` unless `ip ospf mtu-ignore` is configured (or physical MTUs are aligned).
4. **Asymmetric Sub-optimal Exit**: When two ABRs summarize the same Area 1 differently, or one ABR loses its Area 0 link while retaining Area 1 connectivity, traffic toward the summary can blackhole at the disconnected ABR. Always maintain a direct Area 0 link between redundant ABRs.

```bash
# Verify OSPF neighbor states, area LSDB counts, and ABR summary routes in FRR
vtysh -c "show ip ospf neighbor"
vtysh -c "show ip ospf database"
vtysh -c "show ip route ospf"
```
