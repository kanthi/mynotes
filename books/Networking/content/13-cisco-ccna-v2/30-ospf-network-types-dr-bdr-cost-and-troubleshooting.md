# Lesson 30 — OSPF Network Types, DR/BDR, Cost and Troubleshooting

## Why this matters on the exam

OSPF troubleshooting exhibits test DR/BDR election, reference bandwidth cost math, point-to-point vs. broadcast network types, and the exact parameters that must match for neighbors to reach `FULL`.

## Two network types

- **Broadcast (default on Ethernet):** Elects a **DR** and **BDR** (40-second wait timer on boot); Hellos every **10 s**, Dead **40 s**.
- **Point-to-Point (`ip ospf network point-to-point`):** Used on serial links or directly wired 2-router Ethernet links—**skips DR/BDR election** for faster convergence (Hellos `10 s`, Dead `40 s`).

## DR and BDR: order in a full room

On a multi-access Ethernet segment with 5 routers, forming a full mesh of adjacencies would require $5 \times 4 / 2 = 10$ adjacencies. Instead, OSPF elects one **DR (Designated Router)** and one **BDR (Backup DR)**. All **DROTHER** routers form `FULL` adjacencies **only** with the DR and BDR (staying in **`2-Way`** with each other).

**DR/BDR Election Rules (non-preemptive!):**
1. Highest **OSPF Interface Priority** (`0–255`, default `1`; **`0` = never become DR/BDR**).
2. Tie-breaker: Highest **OSPF Router ID**.

### Worked example
On a shared Ethernet VLAN, `R1` (`priority 1`, RID `1.1.1.1`), `R2` (`priority 100`, RID `2.2.2.2`), and `R3` (`priority 0`, RID `9.9.9.9`) boot together:
- `R2` wins **DR** (highest priority `100`).
- `R1` wins **BDR** (priority `1`; `R3` has priority `0` so it cannot participate despite the highest RID!).
- If `R4` (`priority 200`) joins 5 minutes later, **no preemption occurs**—`R2` stays DR until `R2` fails or OSPF is cleared.

## The cost

$$\text{OSPF Cost} = \frac{\text{Reference Bandwidth}}{\text{Interface Bandwidth}}$$

Default Reference Bandwidth is **`100 Mbps`** (`10^8 bps`)! That means FastEthernet (100M), Gigabit (1G), and 10G links **all compute to cost `1`** unless you raise the reference bandwidth!

### Three ways to change the cost
1. **Raise Reference Bandwidth globally (best practice on ALL routers):**
   ```cisco
   HQ-R1(config-router)# auto-cost reference-bandwidth 10000
   ```
   (`10000` Mbps = 10 Gbps → 10G = cost `1`, 1G = cost `10`, 100M = cost `100`.)
2. **Explicit interface cost:** `ip ospf cost 50` (takes precedence over bandwidth calculation).
3. **Change interface bandwidth:** `bandwidth 100000` (in Kbps; affects QoS/EIGRP too, so prefer `ip ospf cost`).

### Worked example
With `auto-cost reference-bandwidth 10000`, `HQ-R1` reaches `BR1` via Path A (two 1G hops: `10 + 10 = 20`) vs. Path B (one 100M hop: `100`). Path A wins (`20 < 100`). Under default `100 Mbps` reference bandwidth, Path B (`1`) would have wrongly beaten Path A (`1 + 1 = 2`)!

## Read the interface

`show ip ospf interface g0/1` reveals everything needed for troubleshooting: **Area**, **Router ID**, **Network Type**, **Cost**, **State (DR/BDR/DROTHER/P2P)**, and **Hello/Dead timers**.

## The checklist

For two OSPF routers to form a `FULL` adjacency, **all** must match:
1. **Area ID** (`area 0` on both ends)
2. **Subnet & Subnet Mask** (on broadcast links)
3. **Hello and Dead Timers** (default `10 s` / `40 s`)
4. **Unique Router IDs** (duplicate RIDs break adjacency!)
5. **Authentication** (type and key)
6. **MTU** (mismatch gets stuck in **`EXSTART/EXCHANGE`**!)
7. **Not `passive-interface`** on either end
8. **Stub area flags**

### Fault 1: the wrong area
`R1` puts `G0/1` in `area 0`; `R2` puts `G0/1` in `area 1` → neighbor never forms; `show ip ospf interface` exposes the mismatch.

### Fault 2: silence after a rebuild
`passive-interface default` was added without `no passive-interface g0/1` → zero Hellos sent on `G0/1`.

### Fault 3: different timers
`R1` has `ip ospf hello-interval 5` (`dead 20`) while `R2` stays at `10/40` → Hellos are dropped; adjacency never forms.

### Use case: after the change of the provider

NetCo upgrades its HQ-to-BR1 circuit from 100 Mbps to 1 Gbps, yet traffic still takes an older 1-hop 100 Mbps backup path instead of the 2-hop 1 Gbps primary path. Because all routers still used default `100 Mbps` reference bandwidth, both 100M and 1G links had cost `1`! Configuring `auto-cost reference-bandwidth 10000` on every router immediately shifts traffic onto the 1 Gbps path.

## Summary

Tune `auto-cost reference-bandwidth` uniformly for modern Gigabit/10G links, use `point-to-point` on 2-router transit links, and troubleshoot stuck neighbors against the 8-item adjacency checklist.

## Key Takeaways

- DR/BDR election is **non-preemptive**; highest priority wins, then highest RID; priority **`0`** opts out.
- Default `100 Mbps` reference bandwidth treats 100M, 1G, and 10G links as identical cost **`1`**—always raise it on **every** router.
- Stuck in **`EXSTART/EXCHANGE`** = **MTU mismatch**!

## Exercise

### Exercise 30 — Repair three OSPF neighbors

1. In Packet Tracer, connect `R1 — R2 — R3` in `area 0`.
2. Inject three faults: mismatch `area 1` on `R2 G0/0`, mismatch `ip ospf hello-interval 5` on `R2 G0/1`, and set `passive-interface g0/1` on `R3`.
3. Diagnose each fault using `show ip ospf neighbor` and `show ip ospf interface`, fix all three, then set `auto-cost reference-bandwidth 10000` on all routers and verify new costs with `show ip route ospf`.

## Quiz

### Quiz 30 — OSPF network types, cost and troubleshooting

1. Two OSPF routers are stuck oscillating in the `EXSTART` state. What is the classic cause?
   - A. Mismatched OSPF Area ID
   - B. Mismatched interface MTU between the two routers
   - C. Passive interface configured
   - D. Different OSPF process IDs (`router ospf 1` vs `router ospf 2`)
2. With default `100 Mbps` reference bandwidth, what OSPF cost is assigned to a 10 Gbps interface?
   - A. `0.01`
   - B. `1`
   - C. `10`
   - D. `100`
3. On a multi-access broadcast segment, what does `ip ospf priority 0` do on a router's interface?
   - A. Forces the router to become DR immediately
   - B. Prevents the router from ever being elected DR or BDR
   - C. Disables OSPF on that interface
   - D. Sets OSPF cost to 0
4. Does the OSPF **process ID** (`router ospf 1` vs. `router ospf 99`) need to match between two neighboring routers?
   - A. Yes, always
   - B. No — process ID is locally significant
   - C. Only in Area 0
   - D. Only on point-to-point links

### Quiz 30 — Answer key and explanations

1. **B** — MTU mismatches pass Hello (`2-Way`) and then hang during DBD exchange (`EXSTART/EXCHANGE`).
2. **B** — OSPF cost is an integer with a floor of `1`; `100 / 10000` rounds up to `1`.
3. **B** — Priority `0` disqualifies an interface from DR/BDR election (it stays DROTHER).
4. **B** — Process IDs are strictly local to each router and do not need to match neighbors.
