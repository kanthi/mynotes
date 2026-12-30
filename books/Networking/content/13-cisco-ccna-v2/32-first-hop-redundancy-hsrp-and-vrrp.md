# Lesson 32 — First Hop Redundancy: Interpreting HSRP and VRRP

## Why this matters on the exam

Every host has only **one** default gateway IP. If that router or distribution switch dies, the entire VLAN loses off-subnet access. CCNA 200-301 v2.0 specifically tests **interpreting** `show standby brief` (HSRP) and `show vrrp` outputs, preemption, and interface tracking.

## The problem

Without a **First Hop Redundancy Protocol (FHRP)**, replacing a failed default gateway forces either manual reconfiguration or waiting for DHCP leases to expire. FHRPs share a **Virtual IP (VIP)** and **Virtual MAC (VMAC)** between two or more routers/L3 switches so failover is invisible to end hosts.

## Two protocols

| Feature | HSRP (Cisco Proprietary) | VRRP (IEEE/IETF Standard — RFC 5798) |
|---|---|---|
| Roles | **Active** and **Standby** | **Master** and **Backup** |
| Default Priority | `100` (higher wins) | `100` (higher wins) |
| Default Preemption | **Disabled** (must add `preempt`) | **Enabled** by default |
| Virtual MAC | `0000.0c07.acXX` (v1) / `0000.0c9f.fXXX` (v2) | `0000.5e00.01XX` |
| Hello / Hold Timers | `3 s` / `10 s` | `1 s` / `~3.6 s` |
| Multicast IP | `224.0.0.2` (v1) / `224.0.0.102` (v2) | `224.0.0.18` |

*(GLBP is Cisco's load-balancing FHRP with 1 AVG and up to 4 AVFs; know its name and role, while focusing on interpreting HSRP and VRRP.)*

## The NetCo configuration

On `HQ-DIST1` (intended Active for VLAN 10):
```cisco
HQ-DIST1(config)# interface vlan 10
HQ-DIST1(config-if)# ip address 10.10.10.2 255.255.255.0
HQ-DIST1(config-if)# standby version 2
HQ-DIST1(config-if)# standby 10 ip 10.10.10.1
HQ-DIST1(config-if)# standby 10 priority 110
HQ-DIST1(config-if)# standby 10 preempt
HQ-DIST1(config-if)# standby 10 track 1 decrement 20
```
On `HQ-DIST2` (Standby): `ip address 10.10.10.3/24`, `standby version 2`, `standby 10 ip 10.10.10.1` (default priority `100`), `standby 10 preempt`. Hosts use **`10.10.10.1`** as their default gateway!

## Read `show standby brief`

```text
HQ-DIST1# show standby brief
                     P indicates configured to preempt.
                     |
Interface   Grp  Pri P State   Active          Standby         Virtual IP
Vl10        10   110 P Active  local           10.10.10.3      10.10.10.1
Vl20        20   100 P Standby 10.10.20.3      local           10.10.20.1
```
- **`State = Active` / `Active = local`:** `HQ-DIST1` currently forwards VLAN 10 traffic.
- **`P` column:** Present means `preempt` is configured; blank means `preempt` is **off**.
- **`Pri`:** Current effective priority (after any tracking decrement).

## Preemption: who gets the job back?

In **HSRP**, preemption is **OFF by default**. If `HQ-DIST1` (`Pri 110`) reboots, `HQ-DIST2` (`Pri 100`) becomes Active. When `HQ-DIST1` comes back online, it stays **Standby** forever unless `standby 10 preempt` is configured! (In VRRP, preemption is ON by default.)

## Tracking: fail in time

If `HQ-DIST1`'s **WAN uplink** fails while its VLAN 10 SVI stays `up/up`, `HQ-DIST1` would remain HSRP Active and blackhole traffic! Configuring `standby 10 track 1 decrement 20` lowers `HQ-DIST1`'s priority from `110` to **`90`** (`< 100`), letting `HQ-DIST2` preempt and take over automatically.

## Read `show vrrp`

In `show vrrp` (or `show vrrp brief`), check:
- `State is Master` vs. `State is Backup`
- `Virtual IP address is 10.10.10.1`
- `Priority is 110`, `Preemption enabled`

## Two classic faults

### Fault 1: the leader does not come back
`HQ-DIST1` shows `Pri 110`, blank `P` column, `State = Standby` while `HQ-DIST2` (`Pri 100`) is `Active`. Fix: add `standby 10 preempt`.

### Fault 2: two leaders
Both `HQ-DIST1` and `HQ-DIST2` show `State = Active` (`Active = local`, `Standby = unknown`)! Caused by a broken trunk/ACL blocking HSRP Hellos (`224.0.0.102` UDP 1985) or mismatched HSRP version (`v1` vs. `v2`) or group numbers between the switches.

### Use case: an upgrade at eleven in the morning

NetCo upgrades IOS XE on `HQ-DIST1` during a maintenance window. Because VLAN 10 has HSRP with `HQ-DIST2` as Standby, reloading `HQ-DIST1` causes only 2 dropped pings before `HQ-DIST2` takes over `10.10.10.1`—and once `HQ-DIST1` finishes booting, `preempt` returns Active status cleanly.

## Summary

HSRP and VRRP eliminate single-gateway outages by sharing a virtual IP/MAC, relying on priority, preemption, and uplink tracking to keep the optimal switch Active.

## Key Takeaways

- **HSRP:** Active/Standby, **preempt OFF by default** (`P` in `show standby brief`).
- **VRRP:** Master/Backup, **preempt ON by default**, open standard.
- Both switches showing `Active / local` and `Standby = unknown` means HSRP Hellos aren't reaching each other (trunk, ACL, or v1/v2 mismatch).

## Exercise

### Exercise 32 — Which switch is the gateway?

1. In Packet Tracer, connect `HQ-DIST1 (3650)` and `HQ-DIST2 (3650)` to `HQ-ACC1 (2960)` with `PC1 (10.10.10.10/24, gateway 10.10.10.1)`.
2. Configure HSRP v2 Group 10 (`VIP 10.10.10.1`) with `HQ-DIST1` priority `110` + `preempt` and `HQ-DIST2` priority `100` + `preempt`.
3. Run `show standby brief`, start a continuous `ping -t 10.10.10.1` from `PC1`, shut down `HQ-DIST1`'s `Vlan10`, and watch `HQ-DIST2` take over Active state.

## Quiz

### Quiz 32 — Interpreting HSRP and VRRP

1. In `show standby brief`, `HQ-DIST1` shows `Pri 110`, blank `P` column, `State Standby`, and `Active 10.10.10.3` (`Pri 100`). Why is `HQ-DIST1` not Active?
   - A. Lower priority wins in HSRP
   - B. `standby 10 preempt` is not configured on `HQ-DIST1`
   - C. HSRP version 2 disables priority
   - D. The virtual IP is wrong
2. What is the key difference in default preemption behavior between HSRP and VRRP?
   - A. HSRP preempt is disabled by default; VRRP preempt is enabled by default
   - B. HSRP preempt is enabled by default; VRRP preempt is disabled by default
   - C. Neither supports preemption
   - D. Both disable preemption by default
3. Both `HQ-DIST1` and `HQ-DIST2` display `State: Active`, `Active: local`, `Standby: unknown` for HSRP Group 10. What is the most likely cause?
   - A. `preempt` is enabled on both
   - B. HSRP Hellos are not reaching each other (e.g., VLAN 10 missing on inter-switch trunk, ACL blocking UDP 1985, or v1/v2 mismatch)
   - C. Priority is tied at 100
   - D. Interface tracking decremented priority by 20
4. `HQ-DIST1` has HSRP priority `110` (`preempt`) and `standby 10 track 1 decrement 20`, while `HQ-DIST2` has priority `100` (`preempt`). What happens when tracked object 1 goes down?
   - A. `HQ-DIST1` stays Active with priority `110`
   - B. `HQ-DIST1` drops to priority `90` and `HQ-DIST2` (`100`) preempts to become Active
   - C. Both routers shut down VLAN 10
   - D. Virtual IP changes to `10.10.10.3`

### Quiz 32 — Answer key and explanations

1. **B** — Without `preempt` (blank `P` column), a higher-priority router will not reclaim Active status after booting up.
2. **A** — HSRP disables preemption by default; VRRP enables preemption by default.
3. **B** — Split-brain Active/Active occurs when peers cannot exchange HSRP Hellos.
4. **B** — `110 - 20 = 90 < 100`, allowing `HQ-DIST2` (with `preempt`) to take over immediately.
