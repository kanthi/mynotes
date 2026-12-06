---
title: OSPF Basics
---

# OSPF Basics

Open Shortest Path First (OSPF) is a link-state Interior Gateway Protocol (IGP) that distributes topological maps rather than distance-vector summaries. Every router in an OSPF area builds an identical Link-State Database (LSDB) from flooded Link-State Advertisements (LSAs) and independently runs Dijkstra's Shortest Path First (SPF) algorithm against that shared graph. Because every router computes paths from the exact same topology, transient routing loops are bounded to the brief window while LSAs propagate and SPF recalculates.

Modern production networks run **OSPFv2** (RFC 2328, IP protocol 89) for IPv4 or **OSPFv3** (RFC 5340 with RFC 5838 address-family extensions) for dual-stack IPv6 and IPv4 over IPv6 link-local transport.

## Link-State Architecture vs. Distance Vector

In a distance-vector protocol, a router receives only what its neighbor believes the distance to a prefix is—routing by rumor. In OSPF, a router advertises its own directly attached links, their IP prefixes, and their interface costs into an LSA.

1. **Neighbor Discovery:** Routers exchange `Hello` packets on multicast `224.0.0.5` (`AllSPFRouters`) in OSPFv2 or `ff02::5` in OSPFv3.
2. **Database Synchronization:** Adjacent routers exchange Database Description (DBD) headers, request missing entries with Link-State Requests (LSR), and receive full records via Link-State Updates (LSU).
3. **Flooding:** Any topology change triggers an immediate LSU flood across the area, acknowledged explicitly via Link-State Acknowledgment (LSAck).
4. **SPF Execution:** Each router places itself at the root of the shortest-path tree, computes the lowest cumulative cost to every node and prefix, and installs the resulting next-hops into the Routing Information Base (RIB).

> [!IMPORTANT]
> Two routers in the same OSPF area can only compute loop-free paths if their LSDBs are bit-for-bit identical. Any filtering of intra-area LSAs breaks the shared graph invariant and causes routing loops or blackholes.

## Areas, Roles, and LSA Types

Flooding every link state change across thousands of routers and prefixes creates excessive SPF churn and LSDB memory pressure. OSPF partitions a domain into a two-tier hierarchy anchored on **Area 0** (the backbone area).

| Router / Area Role | Responsibility |
| :--- | :--- |
| **Internal Router** | All interfaces belong to a single area; maintains one LSDB. |
| **Area Border Router (ABR)** | Connects one or more non-backbone areas to Area 0; maintains a separate LSDB per attached area and summarizes topology between them. |
| **Autonomous System Boundary Router (ASBR)** | Injects external prefixes (static, connected, or BGP-redistributed) into OSPF. |
| **Stub / Totally Stubby Area** | Blocks Type 5 External LSAs (and Type 3/4 Summary LSAs in Totally Stubby), replacing them with an ABR-originated default route. |
| **Not-So-Stubby Area (NSSA)** | Blocks Type 5 External LSAs from the backbone while allowing local ASBRs to originate Type 7 LSAs that the ABR translates to Type 5 at the Area 0 boundary. |

### Core LSA Types

| Type | Name | Scope | Originator & Purpose |
| :--- | :--- | :--- | :--- |
| **1** | Router LSA | Intra-area | Every router; describes its active links, neighbors, and interface costs within the area. |
| **2** | Network LSA | Intra-area | Designated Router (DR) on multi-access segments; lists all attached routers on that broadcast domain. |
| **3** | Summary LSA | Inter-area | ABR; advertises reachable prefixes from one area into another as cost-summarized vectors. |
| **4** | ASBR Summary LSA | Inter-area | ABR; advertises the reachability and cost to an ASBR located in another area. |
| **5** | AS External LSA | Domain-wide | ASBR; advertises redistributed external prefixes across all non-stub areas. |
| **7** | NSSA External LSA | Intra-NSSA | ASBR inside an NSSA; translated into Type 5 by an ABR for backbone distribution. |

In **OSPFv3**, Type 1 and Type 2 LSAs carry pure topology (router IDs and interface IDs) with no IP prefixes. Prefix reachability moves to **Type 8 (Link LSA)** for link-local next-hops and **Type 9 (Intra-Area Prefix LSA)** for routable prefixes, which keeps topology recalculations decoupled from prefix churn.

## Interface Network Types and DR/BDR Election

OSPF models links according to the underlying media. Choosing the wrong network type is one of the most common sources of suboptimal convergence.

| Network Type | DR / BDR Elected | Hello / Dead (Default) | Typical Use Case |
| :--- | :--- | :--- | :--- |
| `broadcast` | Yes (`224.0.0.6` for DR/BDR) | 10s / 40s | Shared L2 Ethernet segments with 3+ routers. |
| `point-to-point` | No | 10s / 40s | Dedicated L3 router-to-router links (including Ethernet P2P). |
| `point-to-multipoint` | No | 30s / 120s | Hub-and-spoke overlays (DMVPN, WireGuard meshes). |

On a `broadcast` interface, routers elect a **Designated Router (DR)** and **Backup Designated Router (BDR)** based on highest interface priority (default `1`, `0` means ineligible) followed by highest Router ID. Non-DR routers (`DROther`) only form `Full` adjacencies with the DR and BDR, remaining in `2-Way` with each other.

> [!TIP]
> On modern routed Ethernet fabrics where every link has only two endpoints (a `/31` IPv4 or `/127` IPv6 link), always configure `point-to-point`. It eliminates the 40-second `Waiting` timer during DR election, removes Type 2 Network LSAs from the LSDB, and cuts SPF graph size in half.

## Reference Bandwidth and Link Cost

OSPF calculates path cost as the sum of outgoing interface costs along a path:

$$\text{Interface Cost} = \max\left(1,\ \left\lfloor \frac{\text{Reference Bandwidth}}{\text{Interface Bandwidth}} \right\rfloor\right)$$

The RFC 2328 default reference bandwidth is **100 Mbps** (`10^8` bps). In any network built with 1 Gbps, 10 Gbps, 25 Gbps, 100 Gbps, or 400 Gbps links, `100 / 1000 = 0.1` floors to `1`, making a 1G backup link look identical in cost to a 400G spine link.

Set `auto-cost reference-bandwidth` uniformly across **every router in the OSPF domain** to at least the fastest link speed in production (for example, `1000000` Mbps = 1 Tbps, or `400000` Mbps = 400 Gbps):

- At `1000000` Mbps (1 Tbps): 400G = cost `2`, 100G = cost `10`, 25G = cost `40`, 10G = cost `100`, 1G = cost `1000`.
- Mismatched reference bandwidths across routers do not prevent adjacencies, but they produce asymmetric routing and unexpected ECMP splits.

## Production Configuration Example (FRRouting)

The following `/etc/frr/frr.conf` snippet configures OSPFv2 and OSPFv3 on a dual-stack leaf/border router with `point-to-point` fabric uplinks, passive host-facing interfaces, BFD integration, and 1 Tbps reference bandwidth.

```text
frr defaults datacenter
hostname r1-edge
!
interface lo
 ip address 10.255.0.1/32
 ipv6 address 2001:db8:ff::1/128
!
interface eth1
 description uplink-to-spine1
 ip address 10.0.1.0/31
 ip ospf network point-to-point
 ip ospf bfd
 ipv6 ospf6 network point-to-point
 ipv6 ospf6 bfd
!
interface eth2
 description local-server-vlan
 ip address 192.168.10.1/24
 ipv6 address 2001:db8:10::1/64
!
router ospf
 ospf router-id 10.255.0.1
 auto-cost reference-bandwidth 1000000
 passive-interface default
 no passive-interface eth1
 timers throttle spf 10 100 5000
 network 10.255.0.1/32 area 0.0.0.0
 network 10.0.1.0/31 area 0.0.0.0
 network 192.168.10.0/24 area 0.0.0.0
!
router ospf6
 ospf6 router-id 10.255.0.1
 auto-cost reference-bandwidth 1000000
 passive-interface default
 no passive-interface eth1
 timers throttle spf 10 100 5000
 interface lo area 0.0.0.0
 interface eth1 area 0.0.0.0
 interface eth2 area 0.0.0.0
```

Verify adjacency state, SPF execution count, and installed ECMP routes via `vtysh`:

```bash
sudo vtysh -c "show ip ospf neighbor" \
           -c "show ip ospf route" \
           -c "show ipv6 ospf6 neighbor" \
           -c "show ip route ospf"
```

## Common Failure Modes

- **Area 0 Partition:** If a failure splits Area 0 into two disconnected components, ABRs cannot route inter-area traffic between the two halves via a non-backbone area. Always ensure redundant physical paths inside Area 0 (or use a virtual link only as an emergency bridge).
- **Suboptimal Exit via Reference-Bandwidth Collapse:** Leaving `reference-bandwidth` at 100 Mbps causes OSPF to treat 1G and 100G links equally, sending bulk traffic across congested 1G out-of-band or backup paths.
- **Asymmetric Network Types (`broadcast` vs `point-to-point`):** Two peers configured with mismatched network types may still reach `Full` if timers match, because both exchange LSAs. However, one side computes transit through a Type 2 Network LSA while the other uses a Type 1 Router-to-Router link, causing SPF validation to reject the path and drop routes silently.
- **Unthrottled SPF on Flapping Links:** Without `timers throttle spf`, a flapping interface triggers back-to-back full SPF runs that starve the control plane. Exponential backoff (e.g., 10 ms initial delay, 100 ms hold, 5000 ms max) protects CPU during fiber flaps while keeping initial failover fast.

For step-by-step adjacency FSM debugging and LSDB inspection, see [OSPF Adjacencies and Database Troubleshooting](01b-ospf-adjacency-diagnostics.md).
