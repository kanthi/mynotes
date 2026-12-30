# Lesson 47 — Integrated NetCo Scenarios

## Why this matters on the exam

Real CCNA simulation labs and multi-exhibit questions never test one protocol in isolation—they combine VLANs, trunks, STP, OSPF, DHCP, NAT, and ACLs on the same topology. This lesson trains you to trace end-to-end across all five domains.

## Scenario 1: the journey of one packet

Trace `PC1` (`10.10.10.10/24`, VLAN 10) at NetCo HQ opening an HTTPS site at `203.0.113.50` (TCP 443) on the Internet:
1. **DNS (L7/UDP 53):** `PC1` queries `10.10.30.10` (via gateway `10.10.10.1`) to resolve the hostname to `203.0.113.50`.
2. **L2 Access & Trunk:** `PC1` ARPs for HSRP VIP `10.10.10.1` (`0000.0c9f.f00a`). `HQ-ACC1` receives the untagged frame on `Fa0/1` (passes Port Security + DAI), tags it **VLAN 10**, and forwards it up LACP `Po1` (`HQ-DIST1` is Root Bridge & HSRP Active).
3. **L3 Routing & OSPF:** `HQ-DIST1` strips the 802.1Q tag, decrements TTL, matches `O*E2 0.0.0.0/0` learned from `HQ-R1`, and forwards across the L3 transit link.
4. **ACL & PAT:** `HQ-R1` checks any inbound ACL, translates `10.10.10.10:51200` → `203.0.113.2:1025` (**PAT overload** between `ip nat inside` and `ip nat outside`), decrements TTL, and forwards to ISP.
5. **Return path:** ISP returns packet to `203.0.113.2:1025` → `HQ-R1` un-NATs back to `10.10.10.10:51200` → OSPF routes to `HQ-DIST1` → `HQ-DIST1` frames it for `PC1`'s MAC over `Po1` → `HQ-ACC1` strips VLAN 10 tag and delivers to `PC1`.

## Scenario 2: a new VLAN from the port to the Internet

Adding **VLAN 60 (`R&D`, `10.10.60.0/24`)** end-to-end across NetCo requires touching **6 layers**—missing even one breaks users:
1. **Access Switch (`HQ-ACC1`):** Create `vlan 60`, assign access ports with PortFast + BPDU Guard + Port Security, add VLAN 60 to `ip dhcp snooping vlan` and `ip arp inspection vlan`, and **`switchport trunk allowed vlan add 60`** on `Po1`.
2. **Distribution Switches (`HQ-DIST1`/`DIST2`):** Create `vlan 60`, allow `60` on trunks, configure `interface vlan 60` + **HSRP Group 60** (`VIP 10.10.60.1`) + **`ip helper-address 10.10.30.10`**, and activate **`ip ospf 1 area 0`** (passive!).
3. **DHCP Server:** Add scope `10.10.60.0/24` with gateway `10.10.60.1` and DNS `10.10.30.10`.
4. **Edge Router (`HQ-R1`):** Confirm OSPF learned `10.10.60.0/24`, confirm NAT ACL permits `10.10.60.0 0.0.0.255` (already covered by `10.10.0.0 0.0.255.255`), and verify no ACL blocks VLAN 60.

## Scenario 3: the bad morning at the branch

At 9 AM, **every user at Branch-1** reports "no Internet, and internal HQ apps are down." Walk the fault tree systematically:
1. **Check a PC (`ipconfig`):** Valid `10.20.10.25/24`, gateway `10.20.10.1` → local L1/L2/DHCP work!
2. **Ping gateway (`10.20.10.1`):** Succeeds (`!`).
3. **On `BR1-R1`, check `show ip ospf neighbor`:** Empty!
4. **Check `show ip interface brief`:** `G0/1` (WAN) is `up / up`.
5. **Check `show ip ospf interface g0/1` and `show logging`:** Shows `%OSPF-4-ERRRCV` / timer mismatch or `passive-interface` accidentally applied during last night's change! Fixing the OSPF config restores `FULL` adjacency, `O*E2 0.0.0.0/0` returns, and both HQ apps and Internet recover immediately.

## A method for mixed cases

When a multi-domain ticket hits, follow **4 checkpoints**:
1. **Endpoint IP & Gateway** (isolates local L1/L2/DHCP vs. L3).
2. **Switch L2 Control** (`show vlan brief`, `show interfaces trunk`, `show etherchannel summary`, `show spanning-tree`, `show ip dhcp snooping`).
3. **Router L3 Control** (`show ip route`, `show ip ospf neighbor`, `show standby brief`).
4. **Policy & Services** (`show access-lists`, `show ip nat translations`, `show logging`, `nslookup`).

### Use case: the silent branch on the day of the test

During a pre-exam Packet Tracer practice run, `BR1-PC1` (`10.20.10.10`) cannot ping `8.8.8.8`. Checking the 4 checkpoints in order reveals **two** stacked bugs: (1) `BR1-SW1` forgot `allowed vlan 10` on its trunk to `BR1-R1`, and (2) `HQ-R1`'s NAT ACL only permitted `10.10.0.0/16`, forgetting `10.20.0.0/16`. Fixing both restores end-to-end ping in 3 minutes.

## Summary

End-to-end mastery means connecting Layer 2 access/trunks/STP, Layer 3 OSPF/HSRP, and Layer 4–7 NAT/ACL/DNS into one continuous packet path.

## Key Takeaways

- Adding a new VLAN touches **access ports, trunks (`add`), SVI/HSRP, DHCP relay/pool, OSPF, NAT ACL, and security ACLs**.
- Always isolate local LAN vs. WAN vs. NAT/DNS using the 4-checkpoint divide-and-conquer workflow.
- Multi-bug scenarios are solved fastest by verifying one hop at a time from source to destination.

## Exercise

### Exercise 47 — A new network from the port to the Internet

1. In Packet Tracer on your NetCo topology, provision **VLAN 60 (`10.10.60.0/24`)** from `HQ-ACC1 Fa0/10` → `Po1` trunk → `HQ-DIST1 SVI/HSRP` → `OSPF Area 0` → `HQ-R1 PAT` → `ISP (8.8.8.8)`.
2. Configure DHCP relay (`ip helper-address`) so a PC plugged into `Fa0/10` obtains a `.60.x` IP automatically and pings `8.8.8.8`.
3. Verify each hop with `show vlan brief`, `show interfaces trunk`, `show ip route ospf`, and `show ip nat translations`.

## Quiz

### Quiz 47 — Scenarios across all domains

1. You add VLAN 60 (`10.10.60.0/24`) to `HQ-ACC1` and `HQ-DIST1` (SVI + OSPF + DHCP). Users in VLAN 60 can ping HQ servers (`10.10.30.50`), **but cannot reach the Internet (`8.8.8.8`)**, while VLAN 10 reaches `8.8.8.8` fine. What is the most likely missing step on `HQ-R1`?
   - A. `HQ-R1` needs `ip routing`
   - B. `HQ-R1`'s NAT overload ACL does not permit `10.10.60.0/24`
   - C. VLAN 60 is missing from `HQ-ACC1`'s trunk
   - D. `HQ-DIST1` needs `spanning-tree portfast`
2. A PC in VLAN 10 receives `10.10.10.45/24` via DHCP and pings `10.10.10.1` (HSRP VIP), yet cannot open any website by hostname or ping `8.8.8.8`. On `HQ-R1`, `show ip route` has no `0.0.0.0/0` entry. Which layer/protocol failed?
   - A. Layer 2 trunking
   - B. Default route / WAN routing on `HQ-R1`
   - C. Port Security
   - D. DHCP Snooping
3. When adding VLAN 60 to an existing trunk on `HQ-ACC1`, which command prevents dropping VLANs 10, 20, and 99?
   - A. `switchport trunk allowed vlan 60`
   - B. `switchport trunk allowed vlan add 60`
   - C. `switchport access vlan 60`
   - D. `no switchport`
4. Which single command on `HQ-R1` immediately proves whether `10.10.60.10`'s outbound traffic is being translated to `HQ-R1`'s public IP?
   - A. `show ip arp`
   - B. `show ip nat translations`
   - C. `show cdp neighbors`
   - D. `show spanning-tree`

### Quiz 47 — Answer key and explanations

1. **B** — Reaching HQ servers proves VLAN 60 L2/SVI/OSPF work; failing only on Internet traffic while VLAN 10 works points directly to the NAT ACL on `HQ-R1`.
2. **B** — Missing `0.0.0.0/0` on `HQ-R1` prevents forwarding to external IPs and stops `default-information originate`.
3. **B** — Always include `add` when appending a VLAN to a live trunk.
4. **B** — `show ip nat translations` lists active Inside Local → Inside Global mappings.
