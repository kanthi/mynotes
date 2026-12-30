# Lesson 23 — Validating Network Documentation with CDP and LLDP

## Why this matters on the exam

CCNA exhibits frequently give you `show cdp neighbors` or `show lldp neighbors detail` output and ask you to reconstruct a topology map, identify management IPs, spot swapped cables, or disable discovery on untrusted ports.

## Neighbors introduce themselves

**CDP (Cisco Discovery Protocol)** and **LLDP (IEEE 802.1AB Link Layer Discovery Protocol)** are **Layer 2** multicast protocols that advertise a device's hostname, local/remote port ID, platform/model, capabilities (Router/Switch/Phone), native VLAN, and management IP to directly connected neighbors—even when Layer 3 IP addressing is broken or unconfigured!

| Feature | CDP | LLDP |
|---|---|---|
| Standard | Cisco proprietary | IEEE 802.1AB (multi-vendor) |
| Default state on Cisco IOS | **Enabled** globally | **Disabled** globally (`lldp run` to enable) |
| Hello / Holdtime | `60 s` / `180 s` | `30 s` / `120 s` |

## Read the output

```text
HQ-ACC1# show cdp neighbors
Device ID        Local Intrfce     Holdtme    Capability  Platform  Port ID
HQ-DIST1         Gig 0/1           148          R S I     WS-C3650  Gig 1/0/1
HQ-DIST2         Gig 0/2           162          R S I     WS-C3650  Gig 1/0/1
```
- **Local Intrfce:** The port on *this* switch (`Gig 0/1`).
- **Port ID:** The port on the *remote* neighbor (`Gig 1/0/1`).
- **Capability:** `R` = Router, `S` = Switch, `I` = IGMP, `H` = Host, `P` = Phone.

## More details

Run **`show cdp neighbors detail`** (or `show lldp neighbors detail`) to see the neighbor's **Management IP address**, IOS version, duplex, and **Native VLAN** (essential for spotting native VLAN mismatches and discovering undocumented management IPs).

## Compare the documentation with reality

### Case 1: two swapped cables
The diagram says `HQ-ACC1 G0/1` connects to `HQ-DIST1 G1/0/1` and `G0/2` connects to `HQ-DIST2 G1/0/1`. Running `show cdp neighbors` reveals `G0/1` sees `HQ-DIST2` and `G0/2` sees `HQ-DIST1`—explaining why an EtherChannel or Root Guard tripped.

### Case 2: a neighbor that nobody knows
`show cdp neighbors` lists an unfamiliar `SEP001B...` or `Switch` on `Fa0/18`—instantly exposing an unauthorized mini-switch plugged under a desk.

## What no neighbor means

Missing CDP/LLDP output on an `up/up` port means one of four things:
1. The neighbor is a non-Cisco device (enable `lldp run`!).
2. CDP/LLDP is disabled on the remote device or local port (`no cdp enable`).
3. A dumb unmanaged switch/media converter or ISP circuit sits in between and drops L2 multicast frames.
4. The port is connected to a PC/printer that does not transmit CDP/LLDP.

## Security

CDP and LLDP leak IOS versions, management IPs, and native VLAN IDs. **Best practice:** disable them on all untrusted WAN/ISP and public edge ports:
```cisco
HQ-R1(config)# interface g0/1
HQ-R1(config-if)# no cdp enable
HQ-R1(config-if)# no lldp transmit
HQ-R1(config-if)# no lldp receive
```
*(Or disable globally with `no cdp run` / `no lldp run`.)*

### Use case: a diagram that is three years old

A new NetCo engineer inherits an outdated Visio diagram with missing switch labels. Starting from `HQ-R1`, they run `show cdp neighbors detail` and `show lldp neighbors detail`, hop via SSH to each discovered management IP, and rebuild an accurate, verified physical map of all 14 switches and APs in 20 minutes—without opening a single wiring closet.

## Summary

CDP and LLDP provide ground-truth Layer 2 topology discovery, management IP lookup, and cable verification, and should be disabled on untrusted external interfaces.

## Key Takeaways

- CDP is Cisco-proprietary (on by default); LLDP is vendor-neutral (`lldp run` to enable).
- Use `show cdp neighbors detail` to find a neighbor's **IP address**, **IOS version**, and **native VLAN**.
- Disable CDP/LLDP on ISP/WAN and untrusted edge ports (`no cdp enable`, `no lldp transmit`).

## Exercise

### Exercise 23 — Check the documentation with CDP

1. In Packet Tracer, connect `HQ-R1` — `HQ-DIST1` — `HQ-ACC1` and enable `lldp run` globally on `HQ-DIST1` and `HQ-ACC1`.
2. Run `show cdp neighbors`, `show cdp neighbors detail`, and `show lldp neighbors` on `HQ-DIST1` to verify every port ID and management IP.
3. Disable CDP on `HQ-R1`'s ISP-facing interface (`no cdp enable`) and verify with `show cdp interface`.

## Quiz

### Quiz 23 — Neighbors and documentation

1. Which command enables IEEE 802.1AB LLDP globally on a Cisco IOS XE switch?
   - A. `cdp run`
   - B. `lldp run`
   - C. `lldp enable`
   - D. `ip lldp`
2. Which command reveals the **IP address** and **IOS software version** of a directly connected Cisco neighbor?
   - A. `show cdp neighbors`
   - B. `show cdp neighbors detail`
   - C. `show mac address-table`
   - D. `show interfaces status`
3. Why should CDP be disabled on a router's ISP-facing WAN interface?
   - A. CDP consumes 50% of WAN bandwidth
   - B. CDP advertises sensitive reconnaissance data (IOS version, hostname, IP) to an untrusted network
   - C. CDP blocks OSPF adjacencies
   - D. CDP disables NAT overload
4. On which OSI layer do CDP and LLDP operate?
   - A. Layer 1
   - B. Layer 2
   - C. Layer 3
   - D. Layer 4

### Quiz 23 — Answer key and explanations

1. **B** — `lldp run` enables LLDP globally; `lldp transmit`/`receive` control it per interface.
2. **B** — `show cdp neighbors` gives a summary table without IPs; adding `detail` shows IP addresses, IOS version, and native VLAN.
3. **B** — Disabling CDP/LLDP on untrusted interfaces prevents leaking device inventory and vulnerability info.
4. **B** — Both CDP and LLDP are Layer 2 protocols and work even when Layer 3 IP routing is not configured.
