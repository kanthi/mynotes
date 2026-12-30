# Lesson 17 — Switching, VLANs and Access Ports

## Why this matters on the exam

Layer 2 forwarding logic (MAC learning, flooding, filtering) and VLAN access-port configuration are the foundation of Domain 2 (25% of the exam).

## How a switch thinks

Every time a frame enters a Catalyst switch port, the switch performs two steps:
1. **Learn (from Source MAC):** Records `(Source MAC, Ingress Port, VLAN)` in the MAC address table (default aging timer: **300 seconds**).
2. **Forward (by Destination MAC):**
   - **Known unicast:** Sends the frame **only** out the matching egress port (filters it from all other ports).
   - **Unknown unicast, Broadcast (`FFFF.FFFF.FFFF`), or Multicast:** **Floods** the frame out every other active port **in the same VLAN** (never back out the ingress port).

### Worked example

`PC1` (`AAAA`) on `Fa0/1` (VLAN 10) sends a frame to `PC2` (`BBBB`) on `Fa0/2` (VLAN 10) while the MAC table is empty:
1. Switch learns `AAAA → Fa0/1 (VLAN 10)`.
2. `BBBB` is unknown → switch floods the frame out all other VLAN 10 ports (`Fa0/2`, trunks carrying VLAN 10), **not** VLAN 20 ports.
3. `PC2` replies (`Src BBBB, Dst AAAA`). Switch learns `BBBB → Fa0/2` and forwards directly to `Fa0/1` with zero flooding.

## VLANs: several switches in one box

A **VLAN (Virtual LAN)** logically partitions one physical switch into multiple isolated broadcast domains:
- **VLAN 1:** Default native/management VLAN (cannot be deleted; avoid placing production users in VLAN 1).
- **Normal range:** `1–1005` (stored in `vlan.dat` in flash).
- **Extended range:** `1006–4094` (requires VTP transparent or off).

## Create a VLAN and assign ports

```cisco
HQ-ACC1(config)# vlan 10
HQ-ACC1(config-vlan)# name USERS
HQ-ACC1(config-vlan)# vlan 20
HQ-ACC1(config-vlan)# name VOICE
HQ-ACC1(config-vlan)# exit
HQ-ACC1(config)# interface range f0/1 - 12
HQ-ACC1(config-if-range)# switchport mode access
HQ-ACC1(config-if-range)# switchport access vlan 10
```

## Verify

- `show vlan brief` — lists all VLANs, status (`active`), and assigned access ports (note: **trunk ports do not appear** in `show vlan brief`!).
- `show mac address-table` — inspect learned MACs per VLAN and port.
- `show interfaces f0/1 switchport` — confirms operational mode (`static access`) and access VLAN.

## Layer 2 port, Layer 3 port, SVI

- **Layer 2 switchport (`switchport`):** Bridges frames inside VLANs; has no IP address.
- **Layer 3 routed port (`no switchport` on a Catalyst 3650):** Acts like a router interface with its own IP address.
- **SVI (`interface vlan 10`):** Virtual Layer 3 interface providing management access (L2 switch) or inter-VLAN routing gateway (L3 switch).

## Two faults you will meet

### The VLAN that no longer exists
If an engineer deletes VLAN 10 (`no vlan 10`) while ports `Fa0/1–12` are still assigned to it, those ports become **orphaned/inactive**—they show `connected` in `show interfaces status` (with VLAN 10) yet disappear from `show vlan brief` and drop all traffic until VLAN 10 is recreated!

### The address that jumps
If the same MAC address rapidly alternates between two switch ports (`%SW_MATM-4-MACFLAP_NOTIF`), you have either a **Layer 2 loop** or a duplicate MAC/misconfigured NIC team.

### Use case: cash desks in the same network as everybody

NetCo's retail showroom had POS cash desks and guest Wi-Fi plugged into the same default VLAN 1. Moving POS ports onto VLAN 40 (`POS`) and guests onto VLAN 50 (`GUEST`) immediately stops guests from seeing POS broadcasts and lets the firewall enforce strict PCI policies between VLANs.

## Summary

Switches learn source MACs, forward known unicasts selectively, flood broadcasts only within a single VLAN, and isolate departments logically via access ports.

## Key Takeaways

- Switches learn on **Source MAC** and forward on **Destination MAC**.
- Deleting a VLAN leaves its assigned access ports **orphaned and dead** until the VLAN is recreated.
- Trunk ports never appear in `show vlan brief` (use `show interfaces trunk` instead).

## Exercise

### Exercise 17 — Prepare an access switch for a new office

1. In Packet Tracer, configure `HQ-ACC1 (2960)` with VLAN 10 (`USERS`), VLAN 20 (`VOICE`), and VLAN 99 (`MGMT`).
2. Assign `Fa0/1–4` to VLAN 10 (`switchport mode access`, `switchport access vlan 10`) and `Fa0/5–6` to VLAN 20.
3. Verify with `show vlan brief` and `show mac address-table`, then intentionally delete VLAN 10 (`no vlan 10`) to see the orphaned-port symptom, and recreate VLAN 10 to restore traffic.

## Quiz

### Quiz 17 — Switching and VLANs

1. Which MAC address field does a switch inspect to populate its MAC address table?
   - A. Destination MAC
   - B. Source MAC
   - C. Broadcast MAC
   - D. OUI only
2. Why do active 802.1Q trunk ports not appear in `show vlan brief`?
   - A. Trunks are shut down by default
   - B. `show vlan brief` only lists access ports assigned to individual VLANs
   - C. Trunks only carry VLAN 1
   - D. A bug in Packet Tracer
3. An administrator deletes VLAN 30 without reassigning `Fa0/10` (which was in VLAN 30). What happens to `Fa0/10`?
   - A. It automatically moves back to VLAN 1
   - B. It becomes an inactive/orphaned port and drops traffic until VLAN 30 is recreated or the port is reassigned
   - C. It converts into a trunk port
   - D. It enables `ip routing`
4. What does a switch do when it receives a frame with an **unknown unicast** destination MAC in VLAN 10?
   - A. Drops it immediately
   - B. Floods it out all other active ports in VLAN 10 (including trunks carrying VLAN 10)
   - C. Floods it out all ports in all VLANs
   - D. Sends an ARP Request on behalf of the sender

### Quiz 17 — Answer key and explanations

1. **B** — Switches always **learn** from the **Source MAC** and **forward** based on the **Destination MAC**.
2. **B** — Use `show interfaces trunk` to view trunk ports and their allowed VLANs.
3. **B** — Deleting an active VLAN orphans its member access ports; they do not revert to VLAN 1.
4. **B** — Unknown unicast frames are flooded within the ingress VLAN only, excluding the ingress port.
