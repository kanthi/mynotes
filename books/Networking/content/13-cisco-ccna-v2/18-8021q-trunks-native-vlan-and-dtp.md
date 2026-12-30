# Lesson 18 — 802.1Q Trunks, Native VLAN and DTP

## Why this matters on the exam

802.1Q tagging, native VLAN mismatches, missing `add` on `allowed vlan`, and DTP negotiation combinations are among the most frequently tested Layer 2 traps on the CCNA.

![Rapid PVST+, LACP EtherChannel, and secured access port blueprint](../../images/diagram-ccna-switching-stp-etherchannel.svg)

## One cable, many VLANs

An **IEEE 802.1Q trunk** carries traffic for multiple VLANs over a single inter-switch link by inserting a **4-byte 802.1Q tag** (TPID `0x8100` + 12-bit VLAN ID + 3-bit CoS priority) after the Source MAC address.

## The native VLAN

Frames belonging to the **native VLAN** (VLAN `1` by default) cross an 802.1Q trunk **untagged**.
- Best practice: change the native VLAN to an unused VLAN (e.g., VLAN `99` or `999`) on **both** ends of the trunk so user traffic is always tagged and VLAN-hopping attacks are mitigated.
- **Native VLAN mismatch:** If `SW1` uses native VLAN 99 and `SW2` uses native VLAN 1, untagged frames from VLAN 99 on `SW1` are silently dumped into VLAN 1 on `SW2`, triggering CDP `%CDP-4-NATIVE_VLAN_MISMATCH` warnings and STP inconsistencies.

## Configure a trunk

```cisco
HQ-ACC1(config)# interface g0/1
HQ-ACC1(config-if)# switchport trunk encapsulation dot1q
HQ-ACC1(config-if)# switchport mode trunk
HQ-ACC1(config-if)# switchport trunk native vlan 99
HQ-ACC1(config-if)# switchport trunk allowed vlan 10,20,30,99
HQ-ACC1(config-if)# switchport nonegotiate
```
*(Note: `switchport trunk encapsulation dot1q` is required on older/multilayer switches like the 3560/3650 that support ISL; 2960 switches only support 802.1Q and accept `switchport mode trunk` directly.)*

## The most dangerous word is the one that is missing

To add VLAN 40 to an existing trunk that already carries `10,20,30,99`:
- **RIGHT:** `switchport trunk allowed vlan add 40`
- **DISASTER:** `switchport trunk allowed vlan 40` — **overwrites** the entire list and instantly drops VLANs 10, 20, 30, and 99 (including your own SSH management session!).

## Read `show interfaces trunk`

```text
Port        Mode         Encapsulation  Status        Native vlan
Gi0/1       on           802.1q         trunking      99

Port        Vlans allowed on trunk
Gi0/1       10,20,30,99

Port        Vlans allowed and active in management domain
Gi0/1       10,20,30,99

Port        Vlans in spanning tree forwarding state and not pruned
Gi0/1       10,20,30,99
```
Read all four tables: a VLAN must be **allowed**, **created locally (active)**, and **STP forwarding** to pass traffic.

## DTP: ports that negotiate

Cisco **Dynamic Trunking Protocol (DTP)** negotiates trunks automatically:

| Local \ Remote | `trunk` | `dynamic desirable` | `dynamic auto` | `access` |
|---|---|---|---|---|
| **`trunk`** | Trunk | Trunk | Trunk | Mismatch (broken) |
| **`dynamic desirable`** | Trunk | Trunk | Trunk | Access |
| **`dynamic auto`** | Trunk | Trunk | **Access** | Access |
| **`access`** | Mismatch | Access | Access | Access |

Best practice: disable DTP everywhere using `switchport nonegotiate` on trunks and `switchport mode access` on edge ports.

## VTP in one paragraph

**VTP (VLAN Trunking Protocol)** propagates VLAN database changes from a VTP Server to Clients across trunks. Because a switch with a higher **configuration revision number** can accidentally wipe every VLAN in the campus, production networks set `vtp mode transparent` or `vtp mode off`.

## Three typical faults

1. **Missing `add` keyword:** Wipes all existing allowed VLANs.
2. **Native VLAN mismatch:** Triggers CDP warnings and leaks traffic between VLANs.
3. **Both sides `dynamic auto`:** Link silently forms an **access** port instead of a trunk—only VLAN 1 passes.

### Use case: a five-second change

An engineer needs to add new CCTV VLAN 40 to `HQ-DIST1 G1/0/1` and types `switchport trunk allowed vlan 40` (forgetting `add`). In one second, 80 users, 60 IP phones, and the engineer's own SSH session drop dead. Only console access (or a pre-scheduled `reload in 5`) saves the day.

## Summary

Always configure trunks explicitly (`mode trunk` + `nonegotiate`), match native VLANs on both ends, and never forget `add` when modifying `allowed vlan`.

## Key Takeaways

- `dynamic auto` + `dynamic auto` = **Access port** (no trunk forms).
- Always use **`switchport trunk allowed vlan add <vlan>`** when appending a VLAN.
- Frames in the **native VLAN** cross an 802.1Q trunk **untagged**.

## Exercise

### Exercise 18 — Connect two switches with a trunk

1. In Packet Tracer, connect `HQ-ACC1 G0/1` to `HQ-DIST1 G1/0/1` with VLANs `10`, `20`, and `99` created on both switches.
2. Configure both ends as explicit 802.1Q trunks with `native vlan 99`, `allowed vlan 10,20,99`, and `switchport nonegotiate`.
3. Verify with `show interfaces trunk`, then intentionally change `HQ-ACC1` native VLAN to `1` to observe the CDP native VLAN mismatch syslog alert, and restore it to `99`.

## Quiz

### Quiz 18 — Trunks and native VLAN

1. Two Catalyst switches are connected directly and both ports are configured as `switchport mode dynamic auto`. What operational mode does the link enter?
   - A. Trunk
   - B. Access
   - C. Err-disabled
   - D. Routed Layer 3
2. Which command safely appends VLAN 40 to a trunk currently allowing VLANs 10, 20, and 99?
   - A. `switchport trunk allowed vlan 40`
   - B. `switchport trunk allowed vlan add 40`
   - C. `switchport access vlan 40`
   - D. `vlan 40 allow`
3. How does an 802.1Q trunk handle frames belonging to the **native VLAN** by default?
   - A. Drops them
   - B. Sends them untagged
   - C. Double-tags them with QinQ
   - D. Encrypts them with DTLS
4. Which command disables DTP frame transmission on a trunk port?
   - A. `no dtp`
   - B. `switchport nonegotiate`
   - C. `spanning-tree bpduguard enable`
   - D. `vtp mode off`

### Quiz 18 — Answer key and explanations

1. **B** — Neither `dynamic auto` port initiates negotiation, so the link falls back to **access** mode.
2. **B** — Without `add`, IOS replaces the entire allowed VLAN list with only VLAN 40.
3. **B** — Native VLAN frames are transmitted untagged across an 802.1Q trunk.
4. **B** — `switchport nonegotiate` stops the switch from sending DTP frames.
