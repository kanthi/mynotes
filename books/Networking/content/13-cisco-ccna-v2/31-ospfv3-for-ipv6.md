# Lesson 31 — OSPFv3 for IPv6

## Why this matters on the exam

CCNA 200-301 v2.0 explicitly expands IPv6 dynamic routing coverage. You must know how OSPFv3 differs from OSPFv2, why it uses `fe80::` next hops and 32-bit Router IDs, and how to configure and verify it cleanly.

## A second process, not an extension

**OSPFv3 (RFC 5340)** runs as an independent routing process alongside OSPFv2 for dual-stack networks. It keeps the same link-state SPF engine, Area 0 backbone, DR/BDR election, and AD (`110`), while redesigning LSAs and interface activation for IPv6.

## The differences

| Feature | OSPFv2 (IPv4) | OSPFv3 (IPv6) |
|---|---|---|
| Multicast addresses | `224.0.0.5` / `224.0.0.6` | **`ff02::5`** (All OSPF) / **`ff02::6`** (DR/BDR) |
| Activation method | `network` statements OR interface | **Interface-only** (`ipv6 ospf <pid> area <id>`) — no `network` command! |
| Next-hop addresses | IPv4 interface IP | **Link-Local (`fe80::`)** address |
| Router ID | 32-bit IPv4 format | **Still 32-bit IPv4 format!** (Manual `router-id` required on IPv6-only routers) |
| Global prerequisite | Enabled by default | Requires **`ipv6 unicast-routing`** |

## Why link-local addresses?

OSPFv3 runs **per-link** rather than per-subnet. Using `fe80::` link-local addresses for Hellos and next hops means you can renumber Global Unicast prefixes without breaking OSPF neighbor adjacencies!

## The router ID: 32 bits, also here

Even on a pure IPv6 router with **zero IPv4 addresses**, OSPFv3 still requires a **32-bit IPv4-formatted Router ID** (e.g., `1.1.1.1`). If no IPv4 address exists anywhere on the router and you forget `router-id`, **OSPFv3 will refuse to start**!

## Configuration

```cisco
HQ-R1(config)# ipv6 unicast-routing
HQ-R1(config)# ipv6 router ospf 1
HQ-R1(config-rtr)# router-id 10.254.0.1
HQ-R1(config-rtr)# passive-interface g0/0
HQ-R1(config-rtr)# exit
HQ-R1(config)# interface g0/0
HQ-R1(config-if)# ipv6 address 2001:db8:cafe:10::1/64
HQ-R1(config-if)# ipv6 ospf 1 area 0
HQ-R1(config)# interface g0/1
HQ-R1(config-if)# ipv6 address 2001:db8:cafe:ff01::1/64
HQ-R1(config-if)# ipv6 ospf 1 area 0
HQ-R1(config-if)# ipv6 ospf network point-to-point
```
*(Modern IOS XE also supports Address-Family `router ospfv3 1` → `address-family ipv6 unicast`, though classic `ipv6 router ospf 1` is standard in Packet Tracer and CCNA labs.)*

## Check

- `show ipv6 ospf neighbor` — verify `FULL` neighbors (note Neighbor ID is 32-bit IPv4 format!).
- `show ipv6 ospf interface brief` — verify participating interfaces, Area 0, and cost.
- `show ipv6 route ospf` — notice every `O` route lists a **`fe80::...` via link-local next hop**!

## Three faults

- **Fault 1: IPv6 takes a detour:** `auto-cost reference-bandwidth 10000` was applied under `router ospf 1` (IPv4) but forgotten under `ipv6 router ospf 1`, leaving IPv6 on default 100 Mbps reference bandwidth.
- **Fault 2: the process without a name (Router ID):** Pure IPv6 router logs `%OSPFv3-4-NORTRID: Process 1 could not pick a router-id` until you configure `router-id 1.1.1.1`.
- **Fault 3: nothing at all:** Forgot **`ipv6 unicast-routing`** globally, or forgot `ipv6 ospf 1 area 0` on the interface.

### Use case: a university goes dual-stack

A university adds IPv6 across its 12-building campus. Engineers enable `ipv6 router ospf 1` on every router, yet Building 7's new IPv6-only switch never forms a neighbor. `show ipv6 ospf` reveals it has no IPv4 addresses and no manual `router-id`. Adding `router-id 10.254.7.1` brings the adjacency to `FULL` immediately.

## Summary

OSPFv3 brings OSPF's Area 0 link-state design to IPv6 using interface-only activation (`ipv6 ospf 1 area 0`), `fe80::` next hops, `ff02::5`/`ff02::6` multicast, and mandatory 32-bit Router IDs.

## Key Takeaways

- OSPFv3 has **no `network` statement**—always enable it directly on each interface (`ipv6 ospf <pid> area <id>`).
- OSPFv3 **still needs a 32-bit Router ID** (`router-id X.X.X.X`), mandatory on IPv6-only routers.
- Expect **`fe80::`** link-local next hops in `show ipv6 route ospf`—that is normal!

## Exercise

### Exercise 31 — Add OSPF for IPv6

1. In Packet Tracer on your `HQ-R1` — `BR1-R1` link, enable `ipv6 unicast-routing` and assign `2001:db8:cafe:10::1/64` (`HQ` LAN), `2001:db8:cafe:20::1/64` (`BR1` LAN), and `2001:db8:cafe:ff01::/64` (transit).
2. Configure `ipv6 router ospf 1` with `router-id 1.1.1.1` / `2.2.2.2` and `ipv6 ospf 1 area 0` on each interface (plus `passive-interface g0/0`).
3. Verify `FULL` adjacency via `show ipv6 ospf neighbor` and `fe80::` next hops via `show ipv6 route ospf`, then ping between IPv6 PCs across both sites.

## Quiz

### Quiz 31 — OSPFv3 for IPv6

1. How do you activate OSPFv3 on a Cisco IOS XE interface?
   - A. Using `network 2001:db8::/32 area 0` under `ipv6 router ospf 1`
   - B. Directly under interface config with `ipv6 ospf 1 area 0`
   - C. Using `ip ospf 1 area 0`
   - D. OSPFv3 activates automatically on all interfaces
2. What type of address appears as the **next-hop IP** for learned routes in `show ipv6 route ospf`?
   - A. Global Unicast Address (`2000::/3`)
   - B. Unique Local Address (`fd00::/8`)
   - C. Link-Local Address (`fe80::/10`)
   - D. Multicast Address (`ff02::5`)
3. On a pure IPv6 router with no IPv4 interfaces, why does OSPFv3 fail to start until configured manually?
   - A. IPv6 requires BGP first
   - B. OSPFv3 still requires a 32-bit IPv4-formatted `router-id`
   - C. IPv6 does not support Area 0
   - D. `ip routing` is off
4. Which multicast addresses does OSPFv3 use for All OSPF Routers and All DR/BDR Routers?
   - A. `224.0.0.5` and `224.0.0.6`
   - B. `ff02::1` and `ff02::2`
   - C. `ff02::5` and `ff02::6`
   - D. `fe80::5` and `fe80::6`

### Quiz 31 — Answer key and explanations

1. **B** — Classic OSPFv3 eliminates `network` statements and binds directly on each interface.
2. **C** — OSPFv3 uses `fe80::` link-local addresses as next hops.
3. **B** — Without an IPv4 address to borrow, you must explicitly enter `router-id X.X.X.X`.
4. **C** — `ff02::5` (All OSPFv3 Routers) and `ff02::6` (All OSPFv3 DR/BDRs).
