# Lesson 05 — Copper and Fiber Cabling, Pinouts and Transceivers

## Why this matters on the exam

CCNA tests physical media limits (100 m copper vs. multi-kilometer fiber), T568A/B pinouts, straight-through vs. crossover wiring, single-mode vs. multimode transceivers, and optical power budgets.

## Copper: twisted pairs

Unshielded Twisted Pair (**UTP**) cancels electromagnetic interference (crosstalk) by twisting wire pairs at different rates. Maximum horizontal Ethernet run is **100 meters** (90 m solid horizontal + 10 m stranded patch cords).

| Category | Max Ethernet Speed (100 m) | Typical Use |
|---|---|---|
| **Cat5e** | 1 Gbps (1000BASE-T) | Legacy access ports |
| **Cat6** | 1 Gbps (100 m) / 10 Gbps (up to 55 m) | Standard office horizontal cabling |
| **Cat6a** | 10 Gbps (10GBASE-T, full 100 m) | Wi-Fi 6/7 AP uplinks, server racks |

## Pinouts: T568A and T568B

- **Straight-through cable:** Same standard on both ends (T568B–T568B is most common). Connects **unlike** devices (PC–Switch, Switch–Router).
- **Crossover cable:** T568A on one end, T568B on the other (swaps pins 1/2 with 3/6 for 10/100 Mbps). Traditionally connects **like** devices (Switch–Switch, Router–Router), though modern Gigabit ports use **Auto-MDIX** to detect and swap automatically.

## Test the cable from the switch

Modern Catalyst IOS XE switches include built-in Time Domain Reflectometry (**TDR**) to locate open or shorted copper pairs without walking to the closet:
```cisco
HQ-ACC1# test cable-diagnostics tdr interface g1/0/12
HQ-ACC1# show cable-diagnostics tdr interface g1/0/12
```
Look for `Normal`, `Open` (cut/unplugged pair at X meters), or `Short`.

## Fiber: light instead of current

Fiber is immune to electromagnetic interference (EMI) and spans far beyond 100 meters:
- **Multimode Fiber (MMF — OM3/OM4 aqua/violet jacket):** Wider core (`50 µm`), LED/VCSEL light at `850 nm`, lower cost, typical reach **300–550 m** at 1G/10G (campus risers and data centers).
- **Single-Mode Fiber (SMF — OS2 yellow jacket):** Narrow core (`9 µm`), laser light at `1310 nm` or `1550 nm`, minimal modal dispersion, reach **10 km to 80+ km** (campus-to-campus and WAN).

## Transceivers

Pluggable optical modules let one switch port support different speeds and distances:
- **SFP:** 1 Gbps (`1000BASE-SX` MMF 550 m, `1000BASE-LX` SMF 10 km).
- **SFP+:** 10 Gbps (`10GBASE-SR` MMF 300–400 m, `10GBASE-LR` SMF 10 km).
- **QSFP+ / QSFP28:** 40 Gbps / 100 Gbps uplinks and spines.

Match transceiver type and wavelength on both ends (`SR` to `SR`, `LR` to `LR`). Never mix SMF and MMF transceivers directly without mode-conditioning hardware.

## Read the optical levels

On Catalyst IOS XE, inspect Digital Optical Monitoring (DOM) with:
```cisco
HQ-DIST1# show interfaces transceiver detail
```
Check **Tx Power (dBm)** and **Rx Power (dBm)** against the High/Low Alarm and Warning thresholds. Low Rx power indicates dirty connectors, tight bend radius, or failing lasers.

### Worked example: an optical budget

Suppose a `10GBASE-LR` link has:
- Minimum Tx power: `-8.2 dBm`
- Receiver sensitivity (min Rx): `-14.4 dBm`
- **Available optical budget:** `(-8.2) - (-14.4) = 6.2 dB`

Your 6 km OS2 run has `0.35 dB/km` fiber loss (`2.1 dB`), 4 connectors at `0.5 dB` each (`2.0 dB`), and 2 splices at `0.1 dB` each (`0.2 dB`). Total path loss = **`4.3 dB`**, leaving **`1.9 dB`** of safety margin—the link will operate cleanly.

### Case: a slow floor and a dirty connector

Floor 4 at NetCo experiences intermittent packet drops on its 10G fiber uplink. `show interfaces transceiver detail` shows Rx power at `-17.8 dBm` (below warning threshold) and rising input CRC errors. Cleaning the LC fiber ferrule with an optical click-cleaner restores Rx power to `-4.2 dBm` and stops all CRC errors.

### Use case: the camera that fails every evening

An outdoor IP camera on a 115-meter Cat5e run drops offline every evening when nearby fluorescent floodlights turn on. Both distance (>100 m) and EMI exceed UTP limits. Replacing the run with armored **OM3/OS2 fiber** and a media converter (or PoE fiber extender) resolves both causes permanently.

## Summary

Choose copper for ≤100 m access runs, multimode fiber for intra-building risers up to ~300–550 m, and single-mode fiber for multi-kilometer links, validating link health with TDR and DOM.

## Key Takeaways

- UTP Ethernet hard limit is **100 meters**; Cat6a supports 10 Gbps across the full 100 m.
- **MMF** (`850 nm`, aqua) = short/medium runs; **SMF** (`1310/1550 nm`, yellow) = long distance (10+ km).
- Always inspect `show interfaces transceiver detail` and clean connectors before replacing fiber.

## Exercise

### Exercise 05 — Choose cables and modules for a new building

1. In Packet Tracer, build a two-building NetCo mini-topology: `HQ-DIST1 (3650)` connected to `HQ-ACC1 (2960)` via **copper straight-through** (`G0/1`), and `HQ-DIST1` connected to `BLDG2-SW1 (3650)` 450 meters away via **fiber** (`G1/1/1` with `GLC-SX-MMD` / `SFP-10G-SR` equivalent module).
2. Connect two switches using a **copper crossover** cable vs. **copper straight-through** cable in Packet Tracer and observe link lights (note which legacy ports lack Auto-MDIX).
3. Verify link speed and media type with `show interfaces status`.

## Quiz

### Quiz 05 — Cabling and transceivers

1. What is the maximum cable length for a standard 1000BASE-T UTP Ethernet link?
   - A. 55 meters
   - B. 100 meters
   - C. 300 meters
   - D. 550 meters
2. Which fiber type and transceiver are appropriate for a 4 km campus-to-campus 10 Gbps link?
   - A. OM3 Multimode with 10GBASE-SR
   - B. Cat6a UTP with RJ-45
   - C. OS2 Single-Mode with 10GBASE-LR
   - D. OM1 Multimode with 1000BASE-SX
3. Which Cisco IOS XE command checks optical Tx/Rx power levels on an SFP+ module?
   - A. `show cable-diagnostics tdr`
   - B. `show interfaces transceiver detail`
   - C. `show cdp neighbors detail`
   - D. `show spanning-tree detail`
4. A 10GBASE-LR link has Tx `-5 dBm`, Rx sensitivity `-14 dBm`, and total fiber/connector loss of `6 dB`. What is the expected Rx power?
   - A. `-11 dBm` (within budget)
   - B. `-19 dBm` (link fails)
   - C. `+1 dBm` (overload)
   - D. `-3 dBm` (within budget)

### Quiz 05 — Answer key and explanations

1. **B** — All twisted-pair Ethernet standards (10/100/1000BASE-T and 10GBASE-T on Cat6a) are limited to 100 meters.
2. **C** — 4 km exceeds multimode reach (~300–400 m at 10G); OS2 single-mode with `10GBASE-LR` supports up to 10 km.
3. **B** — `show interfaces transceiver detail` displays DOM temperature, voltage, Tx power, and Rx power.
4. **A** — `-5 dBm - 6 dB = -11 dBm`, which is 3 dB stronger than the `-14 dBm` minimum sensitivity.
