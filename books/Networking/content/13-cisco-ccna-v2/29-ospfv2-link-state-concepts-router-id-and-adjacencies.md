# Lesson 29 — OSPFv2: Link-State Concepts, Router ID and Adjacencies

## Why this matters on the exam

Single-area OSPFv2 is the flagship dynamic routing protocol of CCNA 200-301 v2.0. You must configure and verify Router IDs, `network` vs. interface-level activation, `passive-interface`, and `default-information originate`.

## Why not static routes everywhere?

Adding a single new VLAN in a 15-router network would require updating static routes on all 14 other routers—and static routes cannot reroute around a failed middle link automatically. **OSPFv2** dynamically discovers neighbors, exchanges topology maps, and recalculates shortest paths in seconds.

## Everybody has the same map

OSPF is a **link-state** protocol (IP protocol `89`, AD `110`, multicast `224.0.0.5` / `224.0.0.6`). Every router in an area floods **LSAs (Link-State Advertisements)** so all routers hold an identical **LSDB (Link-State Database)**, then each runs Dijkstra's **SPF algorithm** independently to compute its own loop-free shortest path tree.

## Areas in one paragraph

OSPF divides large networks into **Areas** to limit LSA flooding and SPF churn. **Area 0 (Backbone)** is mandatory; all other areas must connect to Area 0 via an **ABR (Area Border Router)**. Single-area CCNA designs place all interfaces in **Area 0**.

## The router ID

Every OSPF router needs a unique 32-bit **Router ID (RID)** chosen in strict precedence order:
1. Explicitly configured **`router-id X.X.X.X`** (best practice!)
2. Highest IPv4 address of any `up/up` **Loopback** interface
3. Highest IPv4 address of any `up/up` **physical** interface

*(Changing a Router ID after OSPF starts requires `clear ip ospf process` or reload.)*

### Worked example
`HQ-R1` has `G0/0 = 10.10.10.1`, `G0/1 = 203.0.113.2`, `Loopback0 = 10.254.0.1`, and no manual `router-id`. Even though `203.0.113.2` is numerically higher, **Loopback0 (`10.254.0.1`) wins** because loopbacks beat physical interfaces!

## How strangers become neighbors

OSPF neighbor state progression: **`Down` → `Init` → `2-Way` → `ExStart` → `Exchange` → `Loading` → `FULL`**.
- **`2-Way`:** Bidirectional Hello seen (DROTHER-to-DROTHER pairs stay in `2-Way` normally!).
- **`FULL`:** Identical LSDBs synchronized—routes are exchanged.

## Configuration: two ways

### Way 1: `network` statements (wildcard mask)
```cisco
HQ-R1(config)# router ospf 1
HQ-R1(config-router)# router-id 10.254.0.1
HQ-R1(config-router)# network 10.10.10.0 0.0.0.255 area 0
HQ-R1(config-router)# network 10.255.0.0 0.0.0.3 area 0
HQ-R1(config-router)# passive-interface g0/0
HQ-R1(config-router)# default-information originate
```
*(Remember: `network` does **not** advertise a route directly—it matches local interfaces to activate OSPF on them!)*

### Way 2: directly at the interface (cleaner, fewer wildcard mistakes)
```cisco
HQ-R1(config)# router ospf 1
HQ-R1(config-router)# router-id 10.254.0.1
HQ-R1(config-router)# passive-interface default
HQ-R1(config-router)# no passive-interface g0/1
HQ-R1(config)# interface g0/0
HQ-R1(config-if)# ip ospf 1 area 0
HQ-R1(config)# interface g0/1
HQ-R1(config-if)# ip ospf 1 area 0
```

## Passive interfaces

Marking user LAN interfaces passive (`passive-interface g0/0` or `passive-interface default` + `no passive-interface <transit>`) **still advertises the LAN subnet** into OSPF, while stopping OSPF Hello packets from leaking onto user VLANs (preventing rogue OSPF adjacencies!).

## The default route for everybody

On the Internet edge router (`HQ-R1`), **`default-information originate`** injects its existing default route (`0.0.0.0/0`) into OSPF as an **`O*E2`** route so every internal router learns how to reach the Internet automatically. (Add `always` to advertise even if no local default route exists.)

## Check

- `show ip ospf neighbor` — verify `FULL` state and Neighbor IDs.
- `show ip ospf interface brief` — verify participating interfaces, area, and cost.
- `show ip route ospf` — verify learned `O` and `O*E2` routes.

### Use case: the third production hall

NetCo adds Hall 3 (`10.10.40.0/24`) on `HQ-DIST1`. With OSPFv2 running, adding `ip ospf 1 area 0` on `interface vlan 40` (and keeping it passive) automatically propagates `10.10.40.0/24` to `HQ-R1`, `HQ-DIST2`, and both branches in under 2 seconds—with zero static route edits.

## Summary

OSPFv2 builds a shared Area 0 topology map using explicit Router IDs, `network` or interface-level bindings, passive LAN interfaces, and `default-information originate`.

## Key Takeaways

- Router ID precedence: **manual `router-id` > highest Loopback > highest physical IP**.
- `passive-interface` stops Hellos on LANs while **still advertising the subnet**.
- `default-information originate` propagates the edge default route across OSPF (`O*E2`).

## Exercise

### Exercise 29 — Start OSPF on two routers

1. In Packet Tracer, connect `HQ-R1` and `BR1-R1` via `10.255.0.0/30` with LANs `10.10.10.0/24` and `10.20.10.0/24`.
2. Configure OSPFv2 process `1` in `area 0` with explicit Router IDs (`1.1.1.1` and `2.2.2.2`), passive LAN interfaces, and `default-information originate` on `HQ-R1`.
3. Verify `FULL` adjacency with `show ip ospf neighbor` and `O` / `O*E2` routes with `show ip route ospf`.

## Quiz

### Quiz 29 — OSPFv2 concepts and adjacencies

1. A router has `G0/0 = 203.0.113.2`, `G0/1 = 10.255.0.1`, `Loopback0 = 10.254.0.1`, and no manual `router-id`. Which IP becomes its OSPF Router ID?
   - A. `203.0.113.2`
   - B. `10.255.0.1`
   - C. `10.254.0.1`
   - D. `0.0.0.0`
2. What effect does `passive-interface g0/0` have under `router ospf 1`?
   - A. Removes `g0/0`'s subnet from OSPF advertisements
   - B. Suppresses OSPF Hellos on `g0/0` while still advertising `g0/0`'s subnet into OSPF
   - C. Shuts down `g0/0`
   - D. Changes `g0/0` to Area 1
3. Which command on an edge router injects its existing default route into OSPF for internal routers?
   - A. `ip route 0.0.0.0 0.0.0.0 ospf`
   - B. `default-information originate`
   - C. `network 0.0.0.0 0.0.0.0 area 0`
   - D. `redistribute connected`
4. Which OSPF neighbor state indicates both routers have fully synchronized their Link-State Databases?
   - A. `2-Way`
   - B. `ExStart`
   - C. `FULL`
   - D. `Init`

### Quiz 29 — Answer key and explanations

1. **C** — Any active Loopback interface beats all physical interfaces regardless of numeric value.
2. **B** — Passive interfaces stay in the LSA so remote routers reach the LAN, without forming adjacencies on user ports.
3. **B** — `default-information originate` injects an `O*E2` default route into OSPF.
4. **C** — `FULL` means full LSDB synchronization; `2-Way` is normal only between two DROTHERs on a broadcast segment.
