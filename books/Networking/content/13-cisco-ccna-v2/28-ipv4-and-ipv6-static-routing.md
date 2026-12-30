# Lesson 28 — IPv4 and IPv6 Static Routing

## Why this matters on the exam

Static routes, default routes, floating static backup routes (custom AD), and IPv6 static routes (including link-local next hops) are core configure-and-verify skills on the CCNA.

## Who needs static routes?

Static routes are ideal for stub branches (one exit path), default routes toward an ISP, backup circuits (floating static), and deterministic host routes—requiring zero CPU or bandwidth overhead.

## Three destinations

- **Network route:** `ip route 10.20.10.0 255.255.255.0 10.255.0.2`
- **Host route (`/32`):** `ip route 10.10.30.50 255.255.255.255 10.255.0.1`
- **Default route (`0.0.0.0/0`):** `ip route 0.0.0.0 0.0.0.0 203.0.113.1`

## Three ways to write the target

1. **Next-hop IP (recursive):** `ip route 10.20.0.0 255.255.0.0 10.255.0.2` — best practice on multi-access Ethernet links.
2. **Exit interface only:** `ip route 10.20.0.0 255.255.0.0 s0/0/0` — safe on point-to-point serial links; **avoid on Ethernet** (causes excessive ARP/Proxy ARP).
3. **Fully specified (both exit interface + next-hop IP):** `ip route 10.20.0.0 255.255.0.0 g0/1 10.255.0.2` — combines zero recursive lookup with clean Ethernet ARP.

## Floating static: the plan B

A **floating static route** is a backup static route configured with an **Administrative Distance higher** than your primary route (e.g., AD `5` to back up a primary static route of AD `1`, or AD `120` to back up an OSPF route of AD `110`):
```cisco
! Primary via ISP-1 (AD 1)
BR1-R1(config)# ip route 0.0.0.0 0.0.0.0 203.0.113.1
! Backup via ISP-2 LTE (AD 5 — hidden until ISP-1 drops!)
BR1-R1(config)# ip route 0.0.0.0 0.0.0.0 198.51.100.1 5
```
### Test it
Verify only the primary route appears in `show ip route`. Shut down the primary WAN interface (`shutdown`); the backup route (`[5/0]`) immediately installs into `show ip route`!

## IPv6 static routes

Requires `ipv6 unicast-routing` globally:
```cisco
BR1-R1(config)# ipv6 unicast-routing
! Default route using Global Unicast next hop:
BR1-R1(config)# ipv6 route ::/0 2001:db8:ff01::1
! Route using a Link-Local next hop (MUST include exit interface!):
BR1-R1(config)# ipv6 route 2001:db8:cafe:30::/64 g0/1 fe80::1
! Floating IPv6 backup route (AD 120):
BR1-R1(config)# ipv6 route ::/0 2001:db8:ff02::1 120
```
**Exam trap:** If an IPv6 static route uses a **`fe80::` link-local next hop**, you **MUST** specify the **exit interface** because `fe80::1` is only meaningful on a specific link!

## Troubleshoot: four questions

- **Fault 1: a next hop that exists only on paper:** If the next-hop IP is not reachable via a connected/known route, IOS does not install the static route in `show ip route`.
- **Fault 2: the way back:** Forward traffic reaches `BR1`, but `BR1` lacks a static route back to `HQ`—pings time out silently.
- **Fault 3: two routers play ping-pong:** `R1` points `10.99.0.0/24` to `R2`, and `R2` points `10.99.0.0/24` back to `R1`, creating a **routing loop** until TTL hits 0 (`traceroute` shows alternating hops!).

### Use case: a clinic that must not lose its patient system

A regional clinic relies on a primary fiber WAN (`OSPF`, AD `110`) to HQ's Electronic Health Records server, backed up by a 5G cellular router. Configuring a floating static route (`ip route 10.10.30.0 255.255.255.0 198.51.100.1 120`) keeps the 5G link silent during normal operations and fails over automatically in seconds when a backhoe cuts the fiber.

## Summary

Static routes give deterministic forwarding for stubs and backup links; set a higher AD for floating backups and always include an exit interface with IPv6 `fe80::` next hops.

## Key Takeaways

- Floating static backup for OSPF (AD 110) needs AD **`> 110`** (e.g., `120` or `200`).
- IPv6 static route with a **`fe80::`** link-local next hop **requires both exit interface and next-hop IP**.
- Always verify routing in **both directions** (forward and return).

## Exercise

### Exercise 28 — A branch with a backup line

1. In Packet Tracer, connect `BR1-R1` to `HQ-R1` over two links: Primary (`G0/1`, `10.255.0.0/30`) and Backup (`G0/2`, `10.255.0.4/30`).
2. Configure primary IPv4 and IPv6 static routes over `G0/1` and floating backups (AD `10`) over `G0/2`.
3. Verify `show ip route static`, shut down `G0/1`, and confirm traffic seamlessly switches to `G0/2` (`[10/0]`).

## Quiz

### Quiz 28 — Static routing

1. Which command configures a floating static default route that activates only if an **OSPF-learned** default route (AD 110) fails?
   - A. `ip route 0.0.0.0 0.0.0.0 198.51.100.1`
   - B. `ip route 0.0.0.0 0.0.0.0 198.51.100.1 50`
   - C. `ip route 0.0.0.0 0.0.0.0 198.51.100.1 120`
   - D. `ip route 0.0.0.0 0.0.0.0 198.51.100.1 100`
2. Why does `ipv6 route 2001:db8:10::/64 fe80::1` fail on Cisco IOS XE?
   - A. `fe80::1` cannot be a next hop
   - B. A link-local next hop requires specifying the **exit interface** as well
   - C. IPv6 does not support static routes
   - D. Missing subnet mask `255.255.255.0`
3. What does alternating two IP addresses in `traceroute` output (`10.255.0.1`, `10.255.0.2`, `10.255.0.1`, `10.255.0.2`...) indicate?
   - A. ECMP load balancing
   - B. A Layer 3 routing loop between the two routers
   - C. Normal NAT translation
   - D. Duplex mismatch
4. What is the default Administrative Distance of a standard static route?
   - A. `0`
   - B. `1`
   - C. `5`
   - D. `90`

### Quiz 28 — Answer key and explanations

1. **C** — To float behind OSPF (AD 110), the static route's AD must be strictly greater than 110 (e.g., `120`).
2. **B** — Link-local addresses exist on every link, so the router must be told which exit interface to use (`ipv6 route 2001:db8:10::/64 g0/1 fe80::1`).
3. **B** — Packets bouncing back and forth until TTL expires is the classic signature of a Layer 3 routing loop.
4. **B** — Default static route AD is `1` (Connected is `0`).
