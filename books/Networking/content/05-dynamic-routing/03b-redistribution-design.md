---
title: Redistribution Design and Route Provenance
---

# Redistribution Design and Route Provenance

Every routing protocol embeds domain-specific metadata to prevent loops: BGP carries `AS_PATH`, OSPF relies on area hierarchy and LSA types, and IS-IS separates Level 1 and Level 2 flooding domains. **Route redistribution** translates prefixes from one protocol's RIB into another at a border router—stripping the source protocol's native loop-prevention metadata in the process.

Because provenance is lost across the boundary, naive redistribution between two protocols at more than one router creates persistent routing loops, blackholes, and metric oscillation.

## Why Mutual Redistribution Loops Happen

When two protocols exchange routes across a single router, feedback is impossible because that router compares both sources locally using Administrative Distance (AD). When **two or more** border routers perform mutual redistribution, a route injected from Domain A into Domain B at Router 1 can be advertised across Domain B to Router 2 and injected *back* into Domain A.

![Route feedback across redundant boundaries](../../images/diagram-concept-redistribution-feedback.svg)

Consider a prefix `10.50.0.0/24` originating in an **EIGRP** (or **RIP** / **iBGP**) domain that connects to an **OSPF** backbone via two redundant Autonomous System Boundary Routers (`R1` and `R2`):

1. `R1` redistributes `10.50.0.0/24` into OSPF as a Type 5 External LSA (OSPF AD `110`).
2. `R2` learns `10.50.0.0/24` from OSPF (AD `110`) and from the native domain. If the native domain has a *higher* AD than OSPF—for example, **iBGP** (AD `200`), **EIGRP External** (AD `170`), or **RIP** (AD `120`)—`R2` prefers the OSPF-learned copy over the native path.
3. `R2` then redistributes its best route (the OSPF-learned copy) back into the native domain with a fresh metric, causing `R1` or downstream routers to flap between the real origin and the looped echo.

> [!CAUTION]
> Never redistribute iBGP into an IGP (`OSPF` or `IS-IS`) at redundant borders without strict tag-based filtering. Because OSPF (AD `110`) and IS-IS (AD `115`) beat iBGP (AD `200`), a redistributed prefix immediately overrides the iBGP route on the peer border router, creating an instant forwarding loop.

## Provenance Tracking with Route Tags and Communities

To restore lost loop-prevention metadata, stamp every redistributed prefix with an explicit **provenance identifier** at ingress to the target protocol and deny any prefix carrying the peer domain's tag at the reverse boundary.

| Boundary Direction | Action on Entry | Reverse Boundary Guard |
| :--- | :--- | :--- |
| **OSPF → BGP** | Match explicit prefix-list; set BGP Large Community `4200000001:10:1` (originated in OSPF). | On **BGP → OSPF**, deny any route carrying `4200000001:10:1`. |
| **BGP → OSPF** | Match explicit prefix-list; set OSPF External `tag 65001` (originated in BGP). | On **OSPF → BGP**, deny any route carrying `tag 65001`. |
| **Static → OSPF** | Match static routes tagged `tag 100` (avoid `redistribute static` unfiltered). | Summarize at ASBR or mark with `E2`/`E1` metric explicitly. |

### OSPF External Metric Types: `E1` vs. `E2`

When injecting routes into OSPF, choose the external metric type deliberately:

- **Type 2 (`E2`, default):** Carries only the external seed metric (default `20`). Internal OSPF cost to the ASBR is only used as a tie-breaker when two ASBRs advertise identical `E2` metrics.
- **Type 1 (`E1`):** Adds the internal OSPF path cost to the external seed metric. Use `E1` when multiple ASBRs advertise the same external prefix and traffic should exit via the topologically closest ASBR.

## Production Configuration Example (FRRouting)

This dual-ASBR FRRouting configuration performs safe, loop-free bidirectional filtering between OSPF and BGP using route tags and BGP Large Communities, bounded by an explicit prefix-list so unintended `/32` host routes or transit prefixes cannot leak across.

```text
ip prefix-list PL-OSPF-TO-BGP seq 10 permit 10.20.0.0/16 le 24
ip prefix-list PL-BGP-TO-OSPF seq 10 permit 172.24.0.0/16 le 24
!
bgp large-community-list standard LC-FROM-OSPF seq 10 permit 4200000001:10:1
!
! --- OSPF -> BGP ---
route-map RM-OSPF-INTO-BGP deny 10
 match tag 65001
!
route-map RM-OSPF-INTO-BGP permit 20
 match ip address prefix-list PL-OSPF-TO-BGP
 set large-community 4200000001:10:1 additive
 set origin igp
!
! --- BGP -> OSPF ---
route-map RM-BGP-INTO-OSPF deny 10
 match large-community LC-FROM-OSPF
!
route-map RM-BGP-INTO-OSPF permit 20
 match ip address prefix-list PL-BGP-TO-OSPF
 set tag 65001
 set metric-type type-1
 set metric 50
!
router ospf
 redistribute bgp route-map RM-BGP-INTO-OSPF
!
router bgp 65001
 address-family ipv4 unicast
  redistribute ospf route-map RM-OSPF-INTO-BGP
 exit-address-family
```

Verify that redistributed routes carry the expected tags and communities on both border routers:

```bash
sudo vtysh -c "show ip ospf database external" \
           -c "show bgp ipv4 unicast large-communities 4200000001:10:1"
```

## Architectural Alternatives to Mutual Redistribution

In 2025–2026 production designs, mutual redistribution between two dynamic protocols is treated as a legacy migration tool rather than a steady-state architecture:

1. **Summarize at the Boundary:** Originate a static aggregate route pointing to `Null0` (`ip route 10.20.0.0/16 Null0`) and advertise it via BGP `network` or OSPF `area range` rather than redistributing dozens of volatile `/24` or `/32` routes.
2. **Use BGP as the Common Overlay:** Run OSPF or IS-IS strictly for loopback and infrastructure link reachability, and carry all tenant, service, and external prefixes inside MP-BGP (or EVPN).
3. **One-Way Redistribution + Default Route:** Inject a conditional default route (`default-information originate`) into the stub/edge domain instead of leaking the entire core routing table into it.

## Common Failure Modes

- **Bare `redistribute connected` Without a Route-Map:** Injects every `/31` point-to-point link and management subnet as Type 5 External LSAs across the entire OSPF domain, bloating the LSDB and triggering full or partial SPF runs whenever an unrelated interface flaps.
- **Forgetting `bgp redistribute-internal` Traps:** Most BGP implementations block iBGP-to-IGP redistribution by default to prevent loops. Enabling `bgp redistribute-internal` without tag guards across dual border routers causes immediate AD-inversion feedback.
- **Unreachable OSPF Forwarding Address:** When redistributing a route whose next-hop sits on a shared OSPF-enabled interface, the ASBR sets the `Forwarding Address` in the Type 5 LSA to that external next-hop. If the shared subnet is passive or missing from OSPF, internal routers cannot resolve the Forwarding Address and silently discard the redistributed route.
