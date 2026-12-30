# Lesson 19 — EtherChannel with LACP at Layer 2 and Layer 3

## Why this matters on the exam

EtherChannel questions test LACP vs. PAgP vs. Static `on` mode matrices, member-port parameter matching, Layer 2 vs. Layer 3 Port-Channels, and reading `show etherchannel summary` flags (`SU`, `RU`, `P`, `s`, `I`).

## Why a bundle

Without EtherChannel, connecting two parallel uplinks between `HQ-ACC1` and `HQ-DIST1` causes Spanning Tree to **block** one link, wasting 50% of your bandwidth. **EtherChannel** aggregates up to 8 active physical links into one logical **Port-Channel (`Po1`)**, so STP treats the bundle as one link while providing combined bandwidth and sub-second failover.

## Three ways to form it

| Protocol | Modes | Valid Pairings That Form a Bundle |
|---|---|---|
| **LACP (IEEE 802.3ad — standard)** | `active`, `passive` | `active + active`, `active + passive` (NOT `passive + passive`) |
| **PAgP (Cisco proprietary)** | `desirable`, `auto` | `desirable + desirable`, `desirable + auto` (NOT `auto + auto`) |
| **Static (No negotiation)** | `on` | `on + on` ONLY (mixing `on` with `active` or `desirable` breaks!) |

Always prefer **LACP (`active`)** in production—it detects miswired links and works across Cisco, Arista, Juniper, and Linux servers.

## A Layer 2 port-channel

```cisco
HQ-ACC1(config)# interface range g0/1 - 2
HQ-ACC1(config-if-range)# channel-group 1 mode active
HQ-ACC1(config-if-range)# exit
HQ-ACC1(config)# interface port-channel 1
HQ-ACC1(config-if)# switchport mode trunk
HQ-ACC1(config-if)# switchport trunk native vlan 99
HQ-ACC1(config-if)# switchport trunk allowed vlan 10,20,30,99
```

## What must be equal

Every member port in an EtherChannel **must** match identically:
- **Speed and duplex**
- **Switchport mode** (access vs. trunk)
- **Access VLAN** (if access) or **Native VLAN & Allowed VLAN list** (if trunk)
- **STP port cost/priority**

*(The `channel-group` number itself is locally significant—`Po1` on `SW1` can connect to `Po5` on `SW2`, though matching numbers is cleaner.)*

## A Layer 3 port-channel

On a multilayer switch (`HQ-DIST1` ↔ `HQ-DIST2`, Cisco 3650):
```cisco
HQ-DIST1(config)# interface range g1/0/23 - 24
HQ-DIST1(config-if-range)# no switchport
HQ-DIST1(config-if-range)# channel-group 10 mode active
HQ-DIST1(config-if-range)# exit
HQ-DIST1(config)# interface port-channel 10
HQ-DIST1(config-if)# no switchport
HQ-DIST1(config-if)# ip address 10.255.0.1 255.255.255.252
```

## Read the summary

```text
HQ-ACC1# show etherchannel summary
Flags:  D - down        P - bundled in port-channel
        I - stand-alone s - suspended
        R - Layer3      S - Layer2
        U - in use      f - failed to allocate aggregator

Group  Port-channel  Protocol    Ports
------+-------------+-----------+-----------------------------------------------
1      Po1(SU)         LACP      Gi0/1(P)   Gi0/2(P)
```
Look for **`Po1(SU)`** (Layer 2, in-use) or **`Po10(RU)`** (Layer 3, in-use) and **`(P)`** next to every member port.

## How traffic is distributed

EtherChannel hashes each flow (e.g., `src-dst-ip` or `src-dst-mac`, configured via `port-channel load-balance src-dst-ip`) onto **one** member link so packets of a single TCP stream never arrive out of order. A single host-to-host transfer is still capped at one physical link's speed; multiple concurrent flows saturate the full bundle.

## Two faults

### One member is suspended
`Gi0/2(s)` or `Gi0/2(I)` usually means mismatched allowed VLANs, mismatched native VLAN, or mismatched speed/duplex on that single member port.

### Nothing is bundled
`Po1(SD)` with ports showing `(I)` standalone usually means both sides are `passive` (LACP), both are `auto` (PAgP), or one side is `on` while the other is `active`.

### Use case: the backup that needs all night

NetCo upgrades its backup server link from 1G to a 4×1G LACP EtherChannel (`4 Gbps` aggregate), yet the nightly backup from one NAS IP to one backup server IP still tops out at `1 Gbps`. Why? EtherChannel load-balancing hashes a single `(src-IP, dst-IP)` flow onto one physical member link. Switching the backup tool to multi-stream transfers across `src-dst-port` hashing (or upgrading to a 10G SFP+ link) solves the bottleneck.

## Summary

LACP EtherChannel merges parallel links into one logical STP/L3 interface when every member shares identical port parameters and compatible negotiation modes.

## Key Takeaways

- LACP `active + passive` works; `passive + passive` and `on + active` fail.
- `Po1(SU)` = L2 up; `Po1(RU)` = L3 up; `(P)` = bundled; `(s)` = suspended; `(I)` = standalone.
- A single TCP flow uses only **one** physical link in an EtherChannel bundle.

## Exercise

### Exercise 19 — Build a bundle and repair another one

1. In Packet Tracer, connect `HQ-ACC1 G0/1–2` to `HQ-DIST1 G1/0/1–2` and configure LACP `channel-group 1 mode active` on both ends with `Po1` set as a trunk (`native vlan 99`, `allowed vlan 10,20,99`).
2. Verify `Po1(SU)` and `(P)` with `show etherchannel summary` and confirm STP sees `Po1` in `show spanning-tree`.
3. Break `G0/2` on `HQ-ACC1` by changing its mode to `passive` on both sides (or mismatching allowed VLAN), inspect the `(I)`/`(s)` flag, then repair it.

## Quiz

### Quiz 19 — EtherChannel

1. Which LACP mode pairing will **fail** to form an EtherChannel?
   - A. `active` + `active`
   - B. `active` + `passive`
   - C. `passive` + `passive`
   - D. None — all LACP pairings work
2. In `show etherchannel summary`, what does `Po10(RU)` indicate?
   - A. Layer 2 Port-Channel, down
   - B. Layer 3 Port-Channel, in use
   - C. Layer 2 Port-Channel, suspended
   - D. PAgP bundle failed
3. Which parameter does **NOT** have to match between two switches forming an LACP EtherChannel?
   - A. Speed and duplex
   - B. Allowed VLAN list
   - C. Native VLAN
   - D. The local `channel-group` number
4. Why does a single file copy between two hosts over a 2×1 Gbps EtherChannel max out at 1 Gbps?
   - A. Spanning Tree blocks the second link
   - B. EtherChannel hashes a single flow onto one member link to prevent out-of-order delivery
   - C. LACP reserves the second link as standby only
   - D. Half-duplex overhead

### Quiz 19 — Answer key and explanations

1. **C** — At least one side must be `active` to initiate LACP negotiation.
2. **B** — `R` = Layer 3 routed Port-Channel; `U` = in use (up).
3. **D** — `channel-group` numbers are locally significant; speed, duplex, mode, native VLAN, and allowed VLANs must match.
4. **B** — Per-flow hashing preserves packet order within a TCP stream, capping any single flow to one link's rate.
