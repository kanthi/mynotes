# Lesson 40 — Port Security, DHCP Snooping and Dynamic ARP Inspection

## Why this matters on the exam

Layer 2 attacks (MAC flooding, rogue DHCP servers, ARP poisoning) bypass Layer 3 firewalls completely. CCNA tests configuring and verifying Cisco's three core switch defenses: **Port Security**, **DHCP Snooping**, and **Dynamic ARP Inspection (DAI)**.

## Port security: who may use this port?

**Port Security** limits how many (and which) MAC addresses can send traffic on an access port—defeating MAC flooding and unauthorized devices:

```cisco
HQ-ACC1(config)# interface range f0/1 - 12
HQ-ACC1(config-if-range)# switchport mode access
HQ-ACC1(config-if-range)# switchport port-security
HQ-ACC1(config-if-range)# switchport port-security maximum 2
HQ-ACC1(config-if-range)# switchport port-security mac-address sticky
HQ-ACC1(config-if-range)# switchport port-security violation restrict
```
*(Port must be explicitly `switchport mode access` first! Default maximum is `1`, default violation is `shutdown`.)*

| Violation Mode | Drops Bad Frames? | Increments Counter? | Sends Syslog/SNMP? | Shuts Port (`err-disabled`)? |
|---|---|---|---|---|
| **`protect`** | Yes | No | No | No |
| **`restrict`** | Yes | **Yes** | **Yes** | No |
| **`shutdown`** (default) | Yes | **Yes** | **Yes** | **Yes (`err-disabled`)** |

## DHCP snooping: who may give out addresses?

**DHCP Snooping** stops rogue DHCP servers (e.g., an employee plugging in a home Wi-Fi router) by classifying every port as **Untrusted** (default—blocks DHCP Offer/ACK!) or **Trusted** (uplinks to the real DHCP server):

```cisco
HQ-ACC1(config)# ip dhcp snooping
HQ-ACC1(config)# ip dhcp snooping vlan 10,20
HQ-ACC1(config)# no ip dhcp snooping information option
HQ-ACC1(config)# interface g0/1
HQ-ACC1(config-if)# ip dhcp snooping trust
HQ-ACC1(config)# interface range f0/1 - 12
HQ-ACC1(config-if-range)# ip dhcp snooping limit rate 15
```

### The binding table
As legitimate DHCP leases pass through, the switch builds the **DHCP Snooping Binding Table** (`MAC ↔ IP ↔ VLAN ↔ Port`)—viewable with **`show ip dhcp snooping binding`**.

## Dynamic ARP Inspection: who tells the truth?

**DAI** defeats ARP spoofing / man-in-the-middle attacks by validating every ARP packet on **untrusted** ports against the **DHCP Snooping Binding Table**! If a host claims an IP that doesn't match its binding, DAI drops the ARP packet and logs an alert:

```cisco
HQ-ACC1(config)# ip arp inspection vlan 10,20
HQ-ACC1(config)# interface g0/1
HQ-ACC1(config-if)# ip arp inspection trust
```

### Hosts with a fixed address
Static-IP servers/printers never use DHCP, so they aren't in the DHCP Snooping Binding Table—DAI would drop their ARPs! Allow them explicitly with an **ARP ACL**:
```cisco
HQ-ACC1(config)# arp access-list STATIC-PRINTERS
HQ-ACC1(config-arp-nacl)# permit ip host 10.10.10.50 mac host 0050.56a1.5555
HQ-ACC1(config)# ip arp inspection filter STATIC-PRINTERS vlan 10
```

## Which function stops what?

| Attack | Defense |
|---|---|
| CAM / MAC table flooding & rogue endpoint plug-in | **Port Security** |
| Rogue DHCP server & DHCP starvation | **DHCP Snooping** (+ `limit rate`) |
| ARP spoofing / Man-in-the-Middle | **Dynamic ARP Inspection (DAI)** (built on DHCP Snooping!) |

## Troubleshoot

- `show port-security interface f0/1` — check `Port Status`, `Violation Mode`, and `Security Violation Count`.
- `show ip dhcp snooping` / `show ip dhcp snooping binding` — confirm VLANs enabled and uplink is **`Trusted`**. (Forgetting `ip dhcp snooping trust` on the uplink breaks DHCP for the entire switch!)
- `show ip arp inspection statistics` — check `Forwarded` vs. `Dropped` ARP packets.

### Use case: the visitor with the home router

A contractor plugs a consumer Wi-Fi router's LAN port into a conference-room jack on `HQ-ACC1`, broadcasting rogue DHCP `192.168.0.x` offers. Because `HQ-ACC1` runs **DHCP Snooping** on VLAN 10 with only uplink `G0/1` trusted, every rogue DHCP Offer from the contractor's port is silently dropped—zero NetCo users are affected.

## Summary

Layer 2 access security layers Port Security (MAC limits), DHCP Snooping (trusted uplinks + binding table), and DAI (ARP validation against the binding table) to harden switch ports against insider and plug-in attacks.

## Key Takeaways

- Port Security requires **`switchport mode access`** first; violation modes are `protect`, `restrict`, and `shutdown` (default).
- **DHCP Snooping** defaults all ports to **untrusted**—always mark switch uplinks / DHCP-server ports **`ip dhcp snooping trust`**.
- **DAI** depends on the **DHCP Snooping Binding Table** (plus ARP ACLs for static-IP hosts).

## Exercise

### Exercise 40 — Protect the ports of an access switch

1. In Packet Tracer on `HQ-ACC1`, enable Port Security (`max 2`, `sticky`, `violation restrict`) on `Fa0/1`, and enable `ip dhcp snooping` + `ip dhcp snooping vlan 10` with `ip dhcp snooping trust` on uplink `G0/1`.
2. Connect a PC to `Fa0/1`, verify it gets a DHCP lease and appears in `show ip dhcp snooping binding` and `show port-security interface f0/1`.
3. Remove `ip dhcp snooping trust` from `G0/1` temporarily to observe DHCP failing, then restore trust.

## Quiz

### Quiz 40 — Port security, DHCP snooping and DAI

1. Which Port Security violation mode drops unauthorized frames, increments the violation counter, and logs a syslog alert **without** putting the port into `err-disabled`?
   - A. `protect`
   - B. `restrict`
   - C. `shutdown`
   - D. `discard`
2. Immediately after enabling `ip dhcp snooping` and `ip dhcp snooping vlan 10` on an access switch, **all** PCs on VLAN 10 fail to obtain DHCP leases. What command was forgotten?
   - A. `switchport port-security` on the PC ports
   - B. `ip dhcp snooping trust` on the uplink port leading to the DHCP server
   - C. `ip routing`
   - D. `spanning-tree portfast`
3. What database does **Dynamic ARP Inspection (DAI)** consult by default to validate ARP packets on untrusted ports?
   - A. OSPF LSDB
   - B. DHCP Snooping Binding Table
   - C. Routing Table
   - D. CDP Neighbor Table
4. How do you allow a static-IP printer (which does not use DHCP) to pass ARP packets on a VLAN protected by DAI?
   - A. Disable DHCP Snooping globally
   - B. Configure an **ARP ACL** and bind it with `ip arp inspection filter`
   - C. Set `switchport mode trunk` on the printer port
   - D. Change Port Security to `protect`

### Quiz 40 — Answer key and explanations

1. **B** — `restrict` drops + logs + counts without shutting down; `protect` drops silently; `shutdown` trips `err-disabled`.
2. **B** — All ports default to untrusted under DHCP Snooping, blocking DHCP Offers from the uplink until `trust` is configured.
3. **B** — DAI cross-checks `(Source MAC, Source IP, VLAN, Port)` against the DHCP Snooping Binding Table.
4. **B** — Static hosts have no DHCP binding entry, so an explicit ARP ACL permits their legitimate IP-to-MAC mapping.
