---
title: BGP Basics
---

# BGP Basics

Border Gateway Protocol (BGP-4, RFC 4271) is the path-vector routing protocol that glues autonomous networks together across the internet and inside large-scale data center fabrics. Unlike IGPs such as OSPF or IS-IS that flood raw link topologies for shortest-path calculation, BGP exchanges **Network Layer Reachability Information (NLRI)**—prefixes paired with policy-rich **Path Attributes**—over explicit unicast TCP sessions (port 179).

Because BGP runs over TCP, it relies on an underlying transport path (connected interfaces or an IGP) to reach peers, scales to millions of prefixes without periodic full-table flooding, and gives operators deterministic control over ingress and egress traffic.

## eBGP vs. iBGP Semantics

BGP operates in two distinct modes depending on whether the peer sits in a different Autonomous System (**eBGP**) or the same Autonomous System (**iBGP**):

| Behavior | eBGP (Different ASN) | iBGP (Same ASN) |
| :--- | :--- | :--- |
| **Default IP TTL / Hop Limit** | `1` (requires direct L3 adjacency unless `ebgp-multihop` is configured) | `255` (typically peered between loopbacks over an IGP) |
| **`AS_PATH` Attribute** | Prepends local ASN on advertisement; drops prefixes containing local ASN (loop prevention) | Does not prepend local ASN |
| **`NEXT_HOP` Attribute** | Rewrites `NEXT_HOP` to local peering IP by default | Preserves `NEXT_HOP` from eBGP edge (requires `next-hop-self` or IGP reachability) |
| **`LOCAL_PREF` Attribute** | Not exchanged with eBGP peers | Propagated to all iBGP peers within the AS |
| **Advertisement Rule** | Advertises best paths to all eBGP and iBGP peers (subject to policy) | **Split-horizon:** routes learned from an iBGP peer are never re-advertised to another iBGP peer |

The iBGP split-horizon rule prevents intra-AS loops because `AS_PATH` does not change inside an AS. Consequently, an AS must either maintain a full $N(N-1)/2$ iBGP mesh or deploy [BGP Route Reflectors](07-bgp-route-reflectors.md) to scale.

> [!IMPORTANT]
> Since **RFC 8212** (Default EBGP Route Propagation Behavior without Policies), modern BGP daemons (including FRRouting in `datacenter` profile, BIRD2, and IOS-XR) **reject all routes in and out** of an eBGP session unless an explicit import and export policy is attached. Always configure explicit policies rather than disabling this safeguard.

## Session Lifecycle and Capabilities

A BGP peer moves through six FSM states before exchanging prefixes:

1. **Idle:** Initializes resources and waits for a start event or connect-retry timer.
2. **Connect:** Initiates TCP 3-way handshake to peer port `179`.
3. **Active:** TCP connection failed or was reset; retries TCP connect (getting stuck toggling between `Connect` and `Active` indicates TCP/179 reachability, firewall, or source-IP issues).
4. **OpenSent:** TCP established; router sends an `OPEN` message containing its ASN, Hold Time (default 90 s or 180 s; 3 s/9 s in DC fabrics), BGP Identifier (Router ID), and Optional Capabilities.
5. **OpenConfirm:** Peer's `OPEN` accepted; waits for initial `KEEPALIVE`.
6. **Established:** Session is up; peers exchange `UPDATE` messages (NLRI + Path Attributes + Withdrawals) and periodic `KEEPALIVE`s.

During `OPEN`, peers negotiate capabilities that enable modern BGP operation:

- **Multiprotocol BGP (MP-BGP, RFC 4760):** Carries IPv6 unicast, EVPN, VPNv4, and FlowSpec over a single session via AFI/SAFI tuples.
- **4-Byte AS Numbers (RFC 6793):** Supports 32-bit ASNs (`4200000000`–`4294967294` private range per RFC 6996).
- **Route Refresh (RFC 2918):** Allows a peer to re-request the full `Adj-RIB-Out` after a policy change without tearing down the TCP session.
- **Extended Next Hop Encoding (RFC 8950):** Advertises IPv4 prefixes with IPv6 next-hops over an IPv6 peering session; see [IPv4 Routes with IPv6 Next-Hops](08-bgp-ipv4-routes-ipv6-next-hops-rfc8950.md).

## The BGP Best-Path Selection Pipeline

When a router receives multiple paths for the same prefix, it evaluates them sequentially through the BGP decision process until a single best path wins (or multiple equal-cost paths are installed when `maximum-paths` ECMP is enabled).

![BGP best-path selection pipeline from Weight and LOCAL_PREF through AS_PATH length, Origin, MED, eBGP over iBGP, IGP metric, and Router ID](../../images/diagram-bgp-decision-process.svg)

Before entering the pipeline, **the `NEXT_HOP` must be reachable** in the local RIB; paths with an unresolvable `NEXT_HOP` are ineligible. Eligible paths are then compared in order:

1. **Highest `Weight` (Cisco/FRR local-only):** Router-local tie-breaker (default `0`, `32768` for locally originated). Never advertised.
2. **Highest `LOCAL_PREF`:** AS-wide preference (default `100`). Higher wins. Used to prefer customer routes over peer routes over transit routes.
3. **Locally Originated:** Prefer routes injected via `network` or `aggregate-address` over `redistribute`, and prefer local over peer-learned.
4. **Shortest `AS_PATH`:** Fewer AS hops wins. (An `AS_SET` counts as 1 hop; `AS_CONFED_SEQUENCE` counts as 0.)
5. **Lowest `ORIGIN`:** `IGP (i)` < `EGP (e)` < `Incomplete (?)`.
6. **Lowest `MED` (Multi-Exit Discriminator):** Optional non-transitive metric compared only between paths received from the **same neighboring AS** (unless `bgp always-compare-med` is configured).
7. **eBGP over iBGP:** Prefer routes learned from an external peer over an internal peer (encourages traffic to exit the AS cleanly).
8. **Lowest IGP Metric to `NEXT_HOP`:** Implements **hot-potato routing**—exit the AS via the closest border router.
9. **ECMP Tie-Break / Multipath:** If `maximum-paths` is enabled and paths remain tied through step 8 (and `AS_PATH` matches, or `bgp bestpath as-path multipath-relax` is set for leaf-spine fabrics), install multiple next-hops into the FIB.
10. **Oldest eBGP Route / Lowest Router ID / Lowest Peer IP:** Deterministic final tie-breakers to prevent route oscillation.

## Production Configuration Example (FRRouting)

This FRRouting configuration establishes an eBGP transit/peer session with RFC 8212 explicit policies, TTL security (GTSM, RFC 5082) on direct links, and an iBGP loopback session using `next-hop-self`.

```text
frr defaults datacenter
hostname border-r1
!
ip prefix-list PL-OUR-PREFIXES seq 10 permit 203.0.113.0/24
ip prefix-list PL-DEFAULT-ONLY seq 10 permit 0.0.0.0/0
!
route-map RM-UPSTREAM-IN permit 10
 match ip address prefix-list PL-DEFAULT-ONLY
 set local-preference 100
!
route-map RM-UPSTREAM-OUT permit 10
 match ip address prefix-list PL-OUR-PREFIXES
!
router bgp 65001
 bgp router-id 10.255.0.1
 bgp log-neighbor-changes
 no bgp default ipv4-unicast
 bgp deterministic-med
 !
 neighbor 198.51.100.1 remote-as 64512
 neighbor 198.51.100.1 description upstream-transit
 neighbor 198.51.100.1 ttl-security hops 1
 !
 neighbor 10.255.0.2 remote-as 65001
 neighbor 10.255.0.2 description ibgp-core-r2
 neighbor 10.255.0.2 update-source lo
 !
 address-family ipv4 unicast
  network 203.0.113.0/24
  neighbor 198.51.100.1 activate
  neighbor 198.51.100.1 route-map RM-UPSTREAM-IN in
  neighbor 198.51.100.1 route-map RM-UPSTREAM-OUT out
  neighbor 198.51.100.1 maximum-prefix 100000 80
  neighbor 10.255.0.2 activate
  neighbor 10.255.0.2 next-hop-self
 exit-address-family
```

Verify session state, negotiated capabilities, and advertised/received routes:

```bash
sudo vtysh -c "show bgp summary" \
           -c "show bgp ipv4 unicast neighbors 198.51.100.1 advertised-routes" \
           -c "show bgp ipv4 unicast 0.0.0.0/0"
```

## Common Failure Modes

- **Blackholed iBGP `NEXT_HOP`:** Leaving out `next-hop-self` on border routers causes internal routers to receive eBGP routes whose `NEXT_HOP` is the external provider's peering IP. If that external `/30` or `/31` is not in the IGP, internal routers mark the path inaccessible and drop traffic.
- **MED Oscillation Without `bgp deterministic-med`:** Because standard BGP compares paths pairwise in arrival order, comparing MED only between same-ASN paths can yield different winners depending on which peer connected first. Always enable `bgp deterministic-med` so paths are grouped by ASN before comparison.
- **Unintended `Active` Loop on Loopback Peering:** Peering iBGP via loopbacks without `update-source lo` causes the router to source TCP/179 from its physical egress IP, which fails the peer's source-IP check and leaves the session stuck in `Active`.
- **Silent Route Drop Under RFC 8212:** Forgetting an inbound or outbound `route-map` on an eBGP peer in modern FRR or BIRD2 results in `0` prefixes received or advertised even though `show bgp summary` reports `Established`. Always check `Policy` / `Inbound/Outbound Route Map` fields in `show bgp neighbors`.
