---
title: IS-IS Basics
---

# IS-IS Basics

Intermediate System to Intermediate System (IS-IS, ISO/IEC 10589 / RFC 1195) is a link-state Interior Gateway Protocol (IGP) that runs **directly over Layer 2 Ethernet frames** rather than over IP. Because IS-IS does not depend on IPv4 or IPv6 headers to form adjacencies or flood Link-State PDUs (LSPs), it carries IPv4, IPv6, MPLS Segment Routing (SR-MPLS), and SRv6 topologies inside a single protocol using extensible **Type-Length-Value (TLV)** encodings. This architectural decoupling from IP is the primary reason large service providers and modern data-center fabrics favor IS-IS over OSPF.

## Protocol Architecture: L2 Encapsulation and NET Addressing

Unlike OSPF—which encapsulates packets in IP protocol 89 and binds adjacencies to IP subnets—IS-IS frames are encapsulated in **IEEE 802.2 LLC** (`DSAP=0xFE`, `SSAP=0xFE`, `Control=0x03`) directly inside an 802.3 Ethernet frame (using the length field rather than an EtherType).

- **Multicast MACs**:
  - All Level-1 ISs: `01:80:c2:00:00:14`
  - All Level-2 ISs: `01:80:c2:00:00:15`
  - All Point-to-Point ISs (often used on P2P links): `09:00:2b:00:00:05` (or standard L1/L2 MACs)

Because IS-IS uses Layer 2 multicast, two routers can form an IS-IS adjacency even if their IPv4/IPv6 interface addresses are mismatched (though IP forwarding still requires matching or unnumbered/link-local addressing).

### Network Entity Title (NET)

Every IS-IS router is identified by an OSI **NET** address configured on the routing process (typically derived from the router's IPv4 loopback). A common 10-byte NET looks like:

```text
49.0001.1921.6800.0001.00
|  |    |              |
|  |    |              +-- NSEL (1 byte): always 00 for a router NET
|  |    +----------------- System ID (6 bytes): unique router ID (e.g. 192.168.0.1 padded)
|  +---------------------- Area ID (2 bytes): 0001
+------------------------- AFI (1 byte): 49 (private/local area, analogous to RFC 1918)
```

> [!TIP]
> **Padding IPv4 Loopbacks into System IDs**: A standard convention for IPv4 loopback `10.255.1.14` is zero-padded 3-digit octets regrouped into three 4-digit hex/BCD blocks: `010.255.001.014` $\to$ `0102.5500.1014`. Keeping a deterministic mapping makes `show isis database` immediately readable during outages.

## Levels, Areas, and the L2 Backbone

IS-IS divides a routing domain into two hierarchical levels. Crucially—and opposite to OSPF—**area boundaries in IS-IS lie on the links between routers**, not inside the routers themselves:

- **Level 1 (L1)**: Intra-area routing. L1 routers only form adjacencies with other L1 (or L1/L2) routers in the **exact same Area ID**. By default, an L1 router learns only intra-area prefixes and reaches external areas via a default route (`ATT` bit set in the L1/L2 router's LSP).
- **Level 2 (L2)**: Inter-area backbone. L2 routers form adjacencies with any other L2 (or L1/L2) router, **regardless of Area ID**. The L2 backbone must be contiguous.
- **Level 1-2 (L1/L2)**: A border router participating in both L1 and L2, maintaining two separate Link-State Databases (LSDBs).

In 2025-2026 production SP and DC cores, the overwhelming default is **flat `level-2-only`** everywhere. Flat L2 eliminates L1/L2 sub-optimal exit routing ("attached bit" attraction without route leaking) and simplifies [SR-MPLS TI-LFA](06b-ti-lfa-repair-lists-sr-mpls.md) and [Flex-Algo](06c-igp-flexible-algorithm.md) deployments.

## Adjacency Formation and DIS vs. OSPF DR

IS-IS exchanges three core PDU types:
1. **IIH (IS-IS Hello)**: Discovers neighbors and verifies parameters (Area ID for L1, MTU, level compatibility).
2. **LSP (Link-State PDU)**: Carries router links, IP prefixes, and Segment Routing TLVs.
3. **CSNP / PSNP (Complete / Partial Sequence Number PDU)**: Synchronizes the LSDB (CSNP summarizes all LSPs; PSNP requests or acknowledges specific LSPs).

### Broadcast vs. Point-to-Point Links

- **Point-to-Point (`network point-to-point`)**: No Designated Intermediate System (DIS) election occurs. Two routers exchange P2P IIHs, sync via CSNP/PSNP, and form a single direct adjacency in the LSP. Always configure `point-to-point` on routed Ethernet links between two routers to halve SPF graph size and speed up convergence.
- **Broadcast (LAN)**: Routers elect a **DIS** (highest priority, default 64; tie-breaker highest MAC address). Unlike OSPF's DR/BDR:
  - **No Backup DIS (BDIS)**: If the DIS fails, a new DIS is elected immediately, and DIS election is **preemptive** (a newly joined router with higher priority takes over).
  - **Full adjacency with all routers**: Every router on the LAN forms adjacencies with all peers, but the DIS generates the **Pseudonode LSP** (representing the LAN) and broadcasts periodic CSNPs every 10 seconds to keep the LAN synchronized.

## Wide Metrics and Multi-Topology (MT-IS-IS)

Legacy IS-IS (RFC 1195) allocated only 6 bits for link metrics (max `63` per link, max `1023` per path)—useless for modern 10G/100G/400G networks. Always enable **Wide Metrics (RFC 5305, TLVs 22 and 135)**:
- Supports 24-bit interface metrics (up to `16,777,215`) and 32-bit path metrics.
- Required for Traffic Engineering, Segment Routing, and Flex-Algo.

For dual-stack IPv4 + IPv6 networks, enable **Multi-Topology IS-IS (RFC 5120, TLVs 222 and 235)** (`multi-topology` in IOS-XR/FRR) so IPv4 and IPv6 compute independent SPF trees if their link topologies differ, rather than assuming congruent IPv4/IPv6 reachability (RFC 5308 single-topology).

## Production Configuration: FRRouting (FRR 10.x)

```text
router isis CORE
 net 49.0001.0102.5500.1001.00
 is-type level-2-only
 metric-style wide
 log-adjacency-changes
 lsp-gen-interval 2
 spf-interval 2
!
interface lo
 ip router isis CORE
 ipv6 router isis CORE
 isis passive
!
interface eth0
 ip router isis CORE
 ipv6 router isis CORE
 isis network point-to-point
 isis metric 100
 isis bfd
```

> [!WARNING]
> **MTU Padding Trap**: By default, IS-IS pads Hello (IIH) packets to the full interface MTU (`1492` or `9000` bytes) to detect MTU mismatches before adjacency comes up. If one side has `mtu 9000` and the other has `mtu 1500`—or if a Layer 2 transport switch drops jumbo frames—the adjacency stays stuck in `INIT` or fails to form. Keep MTU consistent end-to-end, or use `no isis hello padding` only as a temporary diagnostic while fixing the underlying L2 MTU.

## Failure Modes and Verification

| Failure Mode | Symptom | Root Cause | Verification Command |
| :--- | :--- | :--- | :--- |
| **Adjacency stuck in `INIT`** | Neighbor seen in `show isis neighbor` as `Init`, never `Up` | Asymmetric MTU (hello padding dropped) or mismatched Level/Area ID | `show isis neighbor detail`; check interface MTU and `is-type` |
| **Duplicate System ID** | Flapping adjacencies and constant LSP purges/regeneration | Two routers cloned with the same `net` System ID | `show isis database` for conflicting hostnames / sequence numbers jumping |
| **IPv6 blackhole in Single-Topology** | IPv6 traffic drops on a link that only has IPv4 enabled | RFC 5308 single-topology assumes every link is dual-stack | Enable `topology ipv6-unicast` (MT-IS-IS, RFC 5120) |
| **Suboptimal L1/L2 routing** | L1 router sends traffic to nearest L1/L2 ABR instead of best exit | L1 only sees `ATT` default route, not L2 specifics | Use flat `level-2-only` or configure L2-to-L1 route leaking |

Verify LSDB synchronization and SPF health with:

```bash
vtysh -c "show isis neighbor"
vtysh -c "show isis database"
vtysh -c "show isis route"
```
