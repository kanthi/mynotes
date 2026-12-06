---
title: 'BGP Route Reflectors: Escaping the iBGP Full Mesh'
---

# BGP Route Reflectors: Escaping the iBGP Full Mesh

Internal BGP (iBGP) prevents routing loops inside an Autonomous System (AS) by forbidding a router from re-advertising a route learned from one iBGP peer to another iBGP peer (the **iBGP split-horizon rule**). Because iBGP does not prepend the local AS number to `AS_PATH`, an AS-internal loop would be undetectable if routers re-advertised iBGP routes freely.

The consequence is quadratic scaling: every iBGP speaker in an AS of $N$ routers must maintain an iBGP session with every other speaker, requiring $\frac{N(N-1)}{2}$ TCP sessions. At $N = 100$ routers, that is 4,950 sessions; at $N = 500$, 124,750 sessions—each carrying full BGP tables and update churn. **BGP Route Reflection (RFC 4456)** replaces the $O(N^2)$ full mesh with an $O(N)$ hub-and-spoke hierarchy while preserving loop-free forwarding.

![iBGP full mesh versus a single route-reflector cluster showing session count reduction, ORIGINATOR_ID and CLUSTER_LIST attributes, reflection rules, and path hiding](../../images/diagram-bgp-route-reflectors.svg)

## Reflection Rules and Loop Prevention

A Route Reflector (RR) classifies its iBGP neighbors into two groups: **clients** (configured with `route-reflector-client`) and **non-clients** (regular iBGP peers, including other RRs in the top-level mesh).

### The Three Forwarding Rules (RFC 4456)

When an RR receives a best path, it applies three deterministic reflection rules:

1. **Learned from an eBGP peer**: Advertise to **all** clients and **all** non-clients (standard BGP behavior).
2. **Learned from a client**: Reflect to **all** other clients (and optionally the originating client if split-horizon is disabled, though normally suppressed) **and** all non-clients.
3. **Learned from a non-client**: Reflect to **all** clients only. **Never** reflect to another non-client (non-clients must still form a full mesh among themselves, or peer with a higher-tier RR).

### Loop Prevention: `ORIGINATOR_ID` and `CLUSTER_LIST`

Because an RR breaks the iBGP split-horizon rule, RFC 4456 introduces two optional, non-transitive attributes to guarantee control-plane loop freedom:

- **`ORIGINATOR_ID` (Type 9)**: A 4-byte BGP Identifier (Router ID) of the iBGP speaker that originated the route into the local AS. The first RR to reflect a route sets `ORIGINATOR_ID` (if not already present). If a router receives an update whose `ORIGINATOR_ID` equals its own BGP Router ID, it **discards** the route.
- **`CLUSTER_LIST` (Type 10)**: A sequence of 4-byte `CLUSTER_ID` values. Each RR that reflects a route **prepends** its own `CLUSTER_ID` (which defaults to its BGP Router ID unless explicitly configured) to `CLUSTER_LIST`. If an RR receives an update whose `CLUSTER_LIST` already contains its own `CLUSTER_ID`, it **discards** the route.

> [!IMPORTANT]
> **Redundant RRs and `CLUSTER_ID`**: In a redundant pair (`RR1`, `RR2`) serving the same client pool, there are two valid designs:
> - **Shared `CLUSTER_ID`**: Both `RR1` and `RR2` use the same `CLUSTER_ID`. Neither RR accepts reflected routes from the other (saving memory), *provided* both RRs maintain direct iBGP sessions to all clients and non-clients. If a client loses its session to `RR1`, `RR2` still has the client's routes directly—*unless* `RR2` only had a session to `RR1`, which would partition the cluster.
> - **Unique `CLUSTER_ID` (2025-2026 best practice)**: Leave `CLUSTER_ID` distinct (equal to each RR's Router ID) and peer `RR1` and `RR2` as non-clients (or clients if hierarchical). This prevents cluster partitioning if a single client-to-RR link fails, at the cost of storing two copies of reflected routes on the RRs.

## Path Hiding and Suboptimal Routing

Route reflection introduces two structural pathologies that do not exist in a full mesh:

### 1. Path Hiding

An RR runs the BGP best-path selection algorithm and reflects **only its single best path** to its clients. Suppose `PE1` and `PE2` both advertise `198.51.100.0/24` with identical `LOCAL_PREF` and `AS_PATH`, and `RR1` prefers `PE1` because `RR1` has a lower IGP metric to `PE1`.

- `RR1` advertises *only* `PE1`'s path to `PE3`.
- `PE3` never learns that `PE2` also reaches `198.51.100.0/24`.
- Result: `PE3` cannot load-balance (ECMP/UCMP) across `PE1` and `PE2`, and if `PE1` fails, `PE3` must wait for `RR1` to withdraw `PE1` and re-advertise `PE2`—slowing failover.

**Fix**: Enable **BGP Additional Paths (ADD-PATH, RFC 7911)** between RRs and clients (see [BGP Large Communities and ADD-PATH](15-bgp-large-communities-and-add-path.md)), or assign unique **Route Distinguishers (RDs)** per PE in MPLS/EVPN L3VPNs so each PE's prefix is distinct (`RD1:prefix` vs. `RD2:prefix`).

### 2. Suboptimal Hot-Potato Routing (IGP Perspective Mismatch)

Because `RR1` evaluates the "closest IGP next-hop" step of BGP best-path selection from **`RR1`'s own location** in the IGP topology rather than `PE3`'s location, `RR1` may reflect `PE1` even though `PE3` is physically adjacent to `PE2`.

**Fix**: Deploy **BGP Optimal Route Reflection (ORR, RFC 9107)** on the RR (which runs SPF from the client's IGP perspective to pick the client's closest exit), or place RRs inline in the same POP/availability zone as their clients.

## Out-of-Band RRs vs. Inline RRs and Next-Hop Preservation

In modern networks, Route Reflectors are almost always **out-of-band** (control-plane only, often virtualized on x86 servers running FRR/BIRD/GoBGP or dedicated control-plane appliances) rather than inline data-plane routers.

> [!CAUTION]
> **Never set `next-hop-self` for iBGP routes on an out-of-band Route Reflector.** If an RR rewrites `NEXT_HOP` to its own loopback when reflecting routes, all data-plane traffic is pulled through the RR—causing severe congestion or blackholing if the RR does not carry transit traffic. RRs must preserve the original `NEXT_HOP` (except in specialized edge cases where an inline RR acts as an MPLS-over-GRE or SRv6 border).

## Production Configuration: FRRouting and Arista EOS

### FRRouting (FRR 10.x) Out-of-Band RR with ADD-PATH

```text
router bgp 65001
 bgp router-id 10.255.0.10
 no bgp default ipv4-unicast
 bgp cluster-id 10.255.0.10
 !
 neighbor CLIENTS peer-group
 neighbor CLIENTS remote-as 65001
 neighbor CLIENTS update-source lo
 !
 neighbor 10.255.0.1 peer-group CLIENTS
 neighbor 10.255.0.2 peer-group CLIENTS
 !
 address-family ipv4 unicast
  neighbor CLIENTS activate
  neighbor CLIENTS route-reflector-client
  neighbor CLIENTS addpath-tx-all-paths
 exit-address-family
```

### Arista EOS RR with Unique Cluster IDs and BGP ORR

```text
router bgp 65001
   router-id 10.255.0.10
   bgp advertise-inactive
   neighbor RR-CLIENTS peer group
   neighbor RR-CLIENTS remote-as 65001
   neighbor RR-CLIENTS update-source Loopback0
   neighbor RR-CLIENTS route-reflector-client
   neighbor RR-CLIENTS maximum-routes 500000
   neighbor 10.255.0.1 peer group RR-CLIENTS
   !
   address-family ipv4
      neighbor RR-CLIENTS activate
      neighbor RR-CLIENTS additional-paths send any
      neighbor RR-CLIENTS additional-paths receive
```

## Failure Modes and Diagnostics

| Failure Mode | Symptom | Root Cause | Verification / Fix |
| :--- | :--- | :--- | :--- |
| **Partitioned Cluster** | Routes from `PE1` disappear on `PE2` when `PE1-RR1` link flaps | `RR1` and `RR2` share a `CLUSTER_ID`, and `PE2` only peers with `RR2` while `PE1` only peers with `RR1` | Use unique `CLUSTER_ID`s per RR or ensure full client-to-RR mesh |
| **Control-Plane Oscillation (MED)** | Continuous BGP UPDATE churn between RRs and clients | Non-deterministic `MED` across ASes combined with route reflection (RFC 3345) | Enable `bgp always-compare-med` and `bgp deterministic-med` on all RRs and PEs |
| **RR Overwhelmed by Churn** | High CPU on RR, BGP hold-timer expirations under link flap | Per-neighbor update formatting instead of peer-groups / update-groups | Group clients with identical outbound policy into `peer-group`s so the RR packs each `UPDATE` once |
| **Traffic Blackholed via RR** | Transit packets hit RR's CPU or drop at RR | `next-hop-self` accidentally applied to RR client peer-group | Remove `next-hop-self` from RR; verify `NEXT_HOP` on client with `show bgp ipv4 unicast <prefix>` |

To verify reflection behavior on FRR, run `show bgp ipv4 unicast <prefix>` on a client and inspect the `Originator:` and `Cluster list:` fields. Every reflected path must show the originating PE's Router ID and the RR's Cluster ID, while `Next hop` remains the originating PE's loopback.
