# Lesson 27 — Interpreting the Routing Table

## Why this matters on the exam

Domain 3 (IP Routing, 20%) revolves around reading `show ip route` exhibits and predicting the exact egress interface and next hop using **Longest Prefix Match**, **Administrative Distance (AD)**, and **Metric**.

![Routing table selection rules, OSPF Area 0, and HSRP gateway redundancy](../../images/diagram-ccna-routing-ospf-fhrp.svg)

## One line, six pieces of information

```text
O    10.20.10.0/24 [110/2] via 10.255.0.2, 01:14:22, GigabitEthernet0/1
```
1. **Route source (`O`):** OSPF (`C` = Connected, `L` = Local `/32`, `S` = Static, `S*` = Default Static, `D` = EIGRP, `B` = BGP).
2. **Destination prefix (`10.20.10.0/24`):** Target network and mask.
3. **Administrative Distance (`110`):** Trustworthiness of the routing source (lower is preferred).
4. **Metric (`2`):** Protocol-specific cost to reach the destination (lower is preferred).
5. **Next-hop IP (`10.255.0.2`):** Upstream router IP.
6. **Age & Exit Interface (`01:14:22`, `GigabitEthernet0/1`):** Route uptime and outgoing interface.

## The table of R1

```text
HQ-R1# show ip route
Gateway of last resort is 203.0.113.1 to network 0.0.0.0

S*    0.0.0.0/0 [1/0] via 203.0.113.1
      10.0.0.0/8 is variably subnetted, 4 subnets, 3 masks
C        10.10.10.0/24 is directly connected, GigabitEthernet0/0.10
L        10.10.10.1/32 is directly connected, GigabitEthernet0/0.10
O        10.20.0.0/16 [110/20] via 10.255.0.2, 00:45:10, GigabitEthernet0/1
S        10.20.10.0/24 [1/0] via 10.255.0.6
O        10.20.10.128/25 [110/2] via 10.255.0.2, 00:45:10, GigabitEthernet0/1
```

## Rule number one: the longest match

When **forwarding a packet**, a router **ALWAYS** picks the matching route in the routing table with the **longest (most specific) prefix length**—completely ignoring Administrative Distance and Metric!
- Packet to `10.20.10.140`: matches `0.0.0.0/0`, `10.20.0.0/16`, `10.20.10.0/24`, and `10.20.10.128/25`.
- Winner: **`10.20.10.128/25`** via `10.255.0.2` (even though `10.20.10.0/24` has AD `1` vs. OSPF AD `110`!).

## Rule number two: how a route gets into the table

**Administrative Distance (AD)** is used **only** when two different protocols advertise the **exact same prefix and mask** (e.g., both Static and OSPF know `10.20.10.0/24`). Lowest AD wins installation into the RIB:

| Route Source | Default AD |
|---|---|
| Connected | `0` |
| Static | `1` |
| eBGP | `20` |
| Internal EIGRP | `90` |
| OSPF | `110` |
| IS-IS | `115` |
| RIP | `120` |
| External EIGRP | `170` |
| iBGP | `200` |

If two routes from the **same** protocol advertise the exact same prefix with equal metric, the router installs both for **Equal-Cost Multi-Path (ECMP)** load balancing.

### Worked example
Packet destined to `10.20.10.50` arrives at `HQ-R1` above:
- Does it match `10.20.10.128/25`? No (`.128–.255`).
- Does it match `10.20.10.0/24`? Yes (24 bits).
- Does it match `10.20.0.0/16`? Yes (16 bits).
- Winner: **`10.20.10.0/24`** via `10.255.0.6`.

## The default route

`0.0.0.0/0` (IPv4) or `::/0` (IPv6) is the **Gateway of Last Resort**—the shortest possible prefix length (`0` bits), matched only when no more-specific route exists. If no default route exists and no route matches, the router drops the packet and sends an ICMP **Destination Unreachable**.

## Ask the router instead of calculating

On a live CLI, verify the exact winning route with:
```cisco
HQ-R1# show ip route 10.20.10.140
```

### Use case: the payroll that went to the wrong place

NetCo adds a temporary `/25` static route during a branch migration and forgets to remove it after moving payroll (`10.20.10.130`) behind an OSPF `/24`. Because `/25` is longer than `/24`, every payroll packet hits the stale static route instead of OSPF. Removing the stale `/25` restores payroll immediately.

## Summary

Routing decisions follow a strict hierarchy: Longest Prefix Match always wins forwarding; Administrative Distance resolves identical-prefix ties between different protocols; Metric resolves ties within the same protocol.

## Key Takeaways

- **Longest Prefix Match beats AD and Metric every time** when prefixes differ.
- Memorize default ADs: Connected `0`, Static `1`, eBGP `20`, EIGRP `90`, OSPF `110`, IS-IS `115`, RIP `120`, iBGP `200`.
- `L` routes in `show ip route` are the router's own `/32` interface IPs.

## Exercise

### Exercise 27 — Where does the packet go?

1. In Packet Tracer on `HQ-R1`, install three routes: `0.0.0.0/0`, `10.20.0.0/16`, and `10.20.10.0/24` pointing to different next hops (or loopbacks/interfaces).
2. Predict which next hop wins for `10.20.10.5`, `10.20.20.5`, and `8.8.8.8`.
3. Verify each prediction with `show ip route <ip>`.

## Quiz

### Quiz 27 — Reading the routing table

1. A router has these routes:
   - `S 10.20.0.0/16 [1/0] via 172.16.1.1`
   - `O 10.20.10.0/24 [110/20] via 172.16.2.1`
   Which next hop is chosen for a packet destined to `10.20.10.42`?
   - A. `172.16.1.1` because Static AD (1) is lower than OSPF AD (110)
   - B. `172.16.2.1` because `/24` is a longer prefix match than `/16`
   - C. Both (ECMP load balancing)
   - D. The packet is dropped
2. What is the default Administrative Distance of **OSPF** on Cisco IOS XE?
   - A. `1`
   - B. `90`
   - C. `110`
   - D. `120`
3. In `show ip route`, what does the code `L` next to `10.10.10.1/32` signify?
   - A. Learned via LLDP
   - B. Local host route for the router's own interface IP
   - C. Loopback-only route
   - D. Legacy RIP route
4. Two different protocols (EIGRP and OSPF) both advertise the exact prefix `192.168.50.0/24`. Which route is installed in the routing table?
   - A. OSPF (AD 110)
   - B. EIGRP (AD 90)
   - C. Both equally
   - D. Whichever has the lower metric

### Quiz 27 — Answer key and explanations

1. **B** — Longest Prefix Match (`/24` over `/16`) always overrides Administrative Distance.
2. **C** — OSPF's default AD is `110`.
3. **B** — IOS 15+/IOS XE automatically adds a `/32` Local (`L`) route for every configured interface IPv4 address.
4. **B** — For an identical prefix/mask, lower Administrative Distance wins (`EIGRP 90 < OSPF 110`).
