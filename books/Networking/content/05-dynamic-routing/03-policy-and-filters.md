---
title: Policy & Filters
---

# Policy & Filters

BGP does not compute a global shortest path; it executes local business and traffic-engineering policy at every Autonomous System boundary. Without disciplined inbound and outbound filtering, a single misconfigured router can leak full transit tables to a peer, accept hijacked prefixes, or blackhole customer traffic.

## The BGP RIB Pipeline

Every BGP speaker processes routes through three conceptual Routing Information Bases per address family and peer:

```text
Peer UPDATE ──▶ [Adj-RIB-In] ──(Inbound Policy)──▶ [Loc-RIB] ──(Outbound Policy)──▶ [Adj-RIB-Out] ──▶ Peer
                                                      │
                                              Best-Path Selection
                                                      │
                                                Kernel / FIB
```

1. **`Adj-RIB-In`:** Stores raw, unfiltered routes received from a neighbor (retained in memory if `soft-reconfiguration inbound` is enabled, or re-requested on demand via RFC 2918 Route Refresh).
2. **`Loc-RIB`:** Holds routes that passed inbound policy. Best-path selection runs exclusively on `Loc-RIB`, installing winners into the system RIB/FIB.
3. **`Adj-RIB-Out`:** Holds the subset of `Loc-RIB` best paths that pass a neighbor's outbound policy.

> [!IMPORTANT]
> Always apply **Route Refresh** (RFC 2918) rather than `soft-reconfiguration inbound` on full-table peers unless you explicitly need to inspect pre-policy rejected routes. Storing an unfiltered `Adj-RIB-In` for multiple full-table peers doubles BGP memory consumption.

## Core Policy Primitives

Routing policies combine match primitives with policy engines (`route-map` in FRR/Cisco, `route-policy` in IOS-XR, `policy-statement` in Junos, `filter` in BIRD2).

### Prefix Lists

Prefix lists match network prefixes and mask lengths using `ge` (greater-than-or-equal) and `le` (less-than-or-equal) bounds. Unlike legacy access lists, prefix lists evaluate contiguous bitmasks directly and reject overly specific de-aggregated prefixes (such as `/25`–`/32` on the global IPv4 internet, where `/24` is the longest routable prefix).

### AS-Path Regular Expressions

AS-path filters match the `AS_PATH` sequence string:

- `^$` — Locally originated routes (empty `AS_PATH`).
- `^64512_` — Routes received directly from neighbor AS `64512`.
- `_64512$` — Routes originated by AS `64512`.
- `.*` — Match any `AS_PATH` (often combined with length limits to drop artificially bloated paths).

### BGP Communities

Communities are opaque metadata tags attached to routes so downstream or upstream routers can trigger actions without hardcoding IP prefixes:

| Community Type | Format | Scope & Best Practice |
| :--- | :--- | :--- |
| **Standard (RFC 1997)** | `ASN:Value` (32-bit, e.g., `65001:100`) | Breaks when using 4-byte ASNs (`> 65535`). |
| **Well-Known** | `NO_EXPORT` (`65535:65281`), `NO_ADVERTISE` (`65535:65282`), `GRACEFUL_SHUTDOWN` (`65535:0`), `BLACKHOLE` (`65535:666`) | Standardized behavior across all compliant BGP speakers. |
| **Large (RFC 8092)** | `GlobalAdmin:Data1:Data2` (96-bit, e.g., `4200000001:100:200`) | **2025–2026 standard.** Works identically for 2-byte and 4-byte ASNs; separates action/region/peer cleanly. |

> [!TIP]
> Strip your own internal informational communities on **inbound** eBGP sessions from external peers, and strip internal-only communities on **outbound** eBGP sessions. Otherwise an external peer can inject your `LOCAL_PREF` or customer-tag communities and hijack your traffic-engineering policy.

## Inbound vs. Outbound Policy Design

A production edge router enforces distinct invariants depending on the neighbor's commercial relationship:

| Relationship | Inbound Policy (From Peer) | Outbound Policy (To Peer) |
| :--- | :--- | :--- |
| **Customer** | Allow **only** customer's registered prefixes (IRR/ROA); drop RPKI Invalid; set high `LOCAL_PREF` (e.g., `200`); tag with customer community. | Advertise full table (or default, per agreement). |
| **Settlement-Free Peer** | Allow **only** peer's cone prefixes; drop RPKI Invalid; drop bogons and `> /24` IPv4 / `> /48` IPv6; set medium `LOCAL_PREF` (`150`); enforce `maximum-prefix`. | Advertise **only** your own prefixes + customer prefixes (never transit/other-peer routes). |
| **Transit Provider** | Drop bogons, your own prefixes, and RPKI Invalid; set low `LOCAL_PREF` (`100`); honor `GRACEFUL_SHUTDOWN` (`65535:0` -> `LOCAL_PREF 0`). | Advertise **only** your own prefixes + customer prefixes. |

### Outbound Traffic Engineering Caveats

- **AS-Path Prepending:** Repeating your ASN (`set as-path prepend 65001 65001`) makes a path look longer, shifting inbound traffic to another link. Keep prepends to **1–3 repetitions**; prepending 5+ times rarely shifts more traffic and leaves you vulnerable to BGP hijacks with shorter paths.
- **RTBH (`65535:666`):** When advertising a `/32` IPv4 or `/128` IPv6 blackhole route to an upstream provider, tag it with `65535:666` (RFC 7999) and `NO_EXPORT` so DDoS traffic is dropped at the provider edge before saturating your transit circuit.

## Production Examples (FRRouting & BIRD2)

### FRRouting (`frr.conf`)

This policy filters bogons, enforces RPKI validation, honors RFC 8326 Graceful Shutdown (`65535:0`), and prevents route leaks by matching Large Communities on outbound eBGP sessions.

```text
ip prefix-list PL-BOGONS seq 10 permit 0.0.0.0/8 le 32
ip prefix-list PL-BOGONS seq 20 permit 10.0.0.0/8 le 32
ip prefix-list PL-BOGONS seq 30 permit 100.64.0.0/10 le 32
ip prefix-list PL-BOGONS seq 40 permit 127.0.0.0/8 le 32
ip prefix-list PL-BOGONS seq 50 permit 169.254.0.0/16 le 32
ip prefix-list PL-BOGONS seq 60 permit 172.16.0.0/12 le 32
ip prefix-list PL-BOGONS seq 70 permit 192.168.0.0/16 le 32
ip prefix-list PL-BOGONS seq 80 permit 224.0.0.0/3 le 32
!
ip prefix-list PL-LONG-PREFIXES seq 10 permit 0.0.0.0/0 ge 25
!
bgp large-community-list standard LC-EXPORT-CUSTOMERS seq 10 permit 4200000001:1:100
bgp community-list standard CL-GSHUT seq 10 permit graceful-shutdown
!
route-map RM-TRANSIT-IN deny 10
 match ip address prefix-list PL-BOGONS
!
route-map RM-TRANSIT-IN deny 20
 match ip address prefix-list PL-LONG-PREFIXES
!
route-map RM-TRANSIT-IN deny 30
 match rpki invalid
!
route-map RM-TRANSIT-IN permit 40
 match community CL-GSHUT
 set local-preference 0
!
route-map RM-TRANSIT-IN permit 50
 set local-preference 100
 set large-community 4200000001:2:200 additive
!
route-map RM-TRANSIT-OUT permit 10
 match large-community LC-EXPORT-CUSTOMERS
```

### BIRD2 (`bird.conf`)

In BIRD2, filters are imperative functions returning `accept` or `reject`:

```text
define OWN_ASN = 4200000001;
define BOGON_V4 = [
  0.0.0.0/8+, 10.0.0.0/8+, 100.64.0.0/10+, 127.0.0.0/8+,
  169.254.0.0/16+, 172.16.0.0/12+, 192.168.0.0/16+, 224.0.0.0/3+
];

filter transit_in {
  if net ~ BOGON_V4 then reject;
  if net.len > 24 then reject;
  if (65535, 0) ~ bgp_community then {
    bgp_local_pref = 0;
  } else {
    bgp_local_pref = 100;
  }
  bgp_large_community.add((OWN_ASN, 2, 200));
  accept;
}

filter transit_out {
  if (OWN_ASN, 1, 100) ~ bgp_large_community then accept;
  reject;
}
```

Test policy behavior in FRR without dropping sessions using Route Refresh:

```bash
sudo vtysh -c "clear ip bgp 198.51.100.1 soft in" \
           -c "show bgp ipv4 unicast neighbors 198.51.100.1 received-routes"
```

## Common Failure Modes

- **Route Leaks from Missing Outbound Filters:** Accepting full tables from Transit A and advertising them to Transit B or Peer C turns your network into an unintended free transit provider, saturating your links and triggering immediate session shutdowns by peers. Always enforce an explicit allow-list (`LC-EXPORT-CUSTOMERS` or explicit customer/self prefix-lists) on every outbound non-customer eBGP session.
- **Implicit Deny After a Single Permit/Deny Clause:** A `route-map` ends with an implicit `deny any`. Writing only a `deny 10` clause for bogons without a trailing `permit` clause drops the entire routing table.
- **Unbounded `maximum-prefix` Absence:** Without `maximum-prefix <limit> <warning-%> restart <minutes>`, a peer accidentally leaking 900,000 routes into a small edge router exhausts FIB/TCAM memory and crashes the control plane.
