# Lesson 21 — Edge Ports for Desktops, Printers, IoT and IP Phones with PoE

## Why this matters on the exam

Access-layer switches connect hundreds of user desks, IP phones, printers, and PoE devices. CCNA tests voice VLAN configuration, `interface range`, and IEEE 802.3af/at/bt PoE power budgeting.

## The template for a desk

A standard NetCo desk port connects a Cisco IP Phone to the switch, with the user's PC daisy-chained off the back of the phone:
```cisco
HQ-ACC1(config)# interface range f0/1 - 24
HQ-ACC1(config-if-range)# description User-Desk-with-IP-Phone
HQ-ACC1(config-if-range)# switchport mode access
HQ-ACC1(config-if-range)# switchport access vlan 10
HQ-ACC1(config-if-range)# switchport voice vlan 20
HQ-ACC1(config-if-range)# spanning-tree portfast
HQ-ACC1(config-if-range)# spanning-tree bpduguard enable
HQ-ACC1(config-if-range)# no shutdown
```

## Differences between devices

- **Desktops / Laptops:** Single access VLAN (`vlan 10`), PortFast + BPDU Guard.
- **Printers / IoT Cameras:** Isolated VLAN (`vlan 40`), static IP or DHCP reservation, strict ACLs (Lesson 39).
- **IP Phones:** Require **voice VLAN** (`vlan 20`, tagged via 802.1Q using CDP/LLDP-MED) + **PoE** power + QoS trust for low latency.

## Configure many ports at once

Use `interface range` (comma-separated or hyphenated: `interface range f0/1 - 12, f0/15 - 20`) to apply uniform templates quickly and prevent single-port typos.

## Power over Ethernet

**PoE** delivers DC electrical power and Ethernet data over the same UTP copper cable—eliminating wall power adapters for IP phones, Wi-Fi APs, and IP cameras.

| Standard | Common Name | Max PSE Power (Switch Port) | Max PD Power (Device) | Typical Devices |
|---|---|---|---|---|
| **IEEE 802.3af** | PoE | `15.4 W` | `12.95 W` | Basic IP phones, simple cameras |
| **IEEE 802.3at** | PoE+ | `30.0 W` | `25.5 W` | Video phones, Wi-Fi 5/6 APs, PTZ cameras |
| **IEEE 802.3bt (Type 3)** | UPOE / 4PPoE | `60.0 W` | `51.0 W` | Wi-Fi 6E/7 APs, thin clients |
| **IEEE 802.3bt (Type 4)** | UPOE+ | `90.0 W` | `71.3 W` | High-power kiosks, PoE lighting |

*(Switch = **PSE** Power Sourcing Equipment; Phone/AP = **PD** Powered Device.)*

## The budget

Every PoE switch has a finite **total PoE power budget** (e.g., `370 W` or `740 W`). Inspect usage with **`show power inline`**.

### Worked example

A 48-port switch has a **`370 W`** PoE budget. You plan to connect:
- 30 IP phones drawing `7.0 W` each = `210 W`
- 6 Wi-Fi 6 APs drawing `25.5 W` each = `153 W`
- Total required = `210 + 153 = 363 W` (fits under `370 W`, leaving only `7 W` margin—adding even one more phone will leave it unpowered!).

## A phone and a PC on one port

When `switchport access vlan 10` and `switchport voice vlan 20` are both configured:
- The switch tells the Cisco IP phone via **CDP** (or **LLDP-MED** for non-Cisco phones) to tag voice frames with **VLAN 20**.
- The PC plugged into the phone's PC port sends **untagged** frames, which the switch places into **VLAN 10**.
- Even though two VLANs traverse one cable, the port remains an **access** port (`show interfaces trunk` will **not** list it; `show interfaces f0/1 switchport` shows both Access Mode VLAN 10 and Voice VLAN 20).

## Two faults

1. **Missing `switchport voice vlan 20`:** Phone boots in the data VLAN (VLAN 10), misses DHCP Option 150, and fails to register with the call manager.
2. **PoE budget exhausted:** Higher-numbered ports stay dark (`power-deny`) in `show power inline`, even though the cable and port config are spotless.

### Use case: ninety phones, twelve of them dark

NetCo deploys 90 new color video IP phones (`12 W` each = `1,080 W`) across two 48-port switches with `370 W` PoE budgets each (`740 W` total). The first ~60 phones power up; the remaining ~30 stay dark (`Ieee PD` denied in `show power inline`). Upgrading to `740 W` PoE+ switches (or dual power supplies) solves the shortfall immediately.

## Summary

Clean edge-port templates combine access + voice VLANs, PortFast/BPDU Guard, and explicit PoE power-budget verification via `show power inline`.

## Key Takeaways

- `802.3af` = `15.4 W`, `802.3at` (PoE+) = `30 W`, `802.3bt` = `60 W / 90 W`.
- On a voice-enabled access port, **voice frames are 802.1Q-tagged** and **PC data frames are untagged**.
- Always check **`show power inline`** when IP phones or APs fail to power on.

## Exercise

### Exercise 21 — Connect desks with phones and check the power

1. In Packet Tracer, place a **3650 PoE switch** (drag an AC power supply into its empty slot!), two **IP Phones (`7960`)**, and two **PCs** chained behind the phones.
2. Configure `Fa0/1` and `Fa0/2` (or `G1/0/1–2`) with `switchport mode access`, `switchport access vlan 10`, `switchport voice vlan 20`, and `spanning-tree portfast`.
3. Verify with `show interfaces g1/0/1 switchport` and `show power inline`.

## Quiz

### Quiz 21 — Edge ports and PoE

1. What is the maximum power supplied by a switch port under **IEEE 802.3at (PoE+)**?
   - A. `15.4 W`
   - B. `30.0 W`
   - C. `60.0 W`
   - D. `90.0 W`
2. On a Catalyst switch port configured with `switchport access vlan 10` and `switchport voice vlan 20`, how are frames from the PC and IP phone sent on the wire?
   - A. Both untagged
   - B. Both tagged
   - C. Voice frames tagged with VLAN 20; PC data frames untagged (VLAN 10)
   - D. PC data frames tagged with VLAN 10; voice frames untagged
3. Which command displays per-port PoE consumption and remaining switch power budget?
   - A. `show interfaces status`
   - B. `show power inline`
   - C. `show vlan brief`
   - D. `show env all`
4. A 24-port switch with a `195 W` PoE budget powers eight `25 W` PoE+ APs (`200 W` total). What happens to the 8th AP?
   - A. All 8 APs run at half speed
   - B. The 8th AP is denied PoE power (`power-deny`)
   - C. The switch automatically switches to 802.3bt
   - D. STP blocks the 8th port

### Quiz 21 — Answer key and explanations

1. **B** — `802.3af` = `15.4 W`; `802.3at` (PoE+) = `30.0 W`; `802.3bt` = `60 W` (Type 3) / `90 W` (Type 4).
2. **C** — The IP phone tags voice frames with VLAN 20 (learned via CDP/LLDP-MED) while forwarding PC frames untagged into the access VLAN.
3. **B** — `show power inline` reports available, used, remaining watts, and per-port PoE status.
4. **B** — `8 × 25 W = 200 W > 195 W`, so the switch denies power to the port that exceeds its budget.
