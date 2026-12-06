---
title: 'Physical Ethernet: Media, Optics, PoE and Fault Isolation'
---

# Physical Ethernet: Media, Optics, PoE and Fault Isolation

Layer 1 failures masquerade as packet loss, TCP stalls, or flapping BGP sessions. Diagnosing them requires understanding what the physical medium, transceiver, and PHY silicon are actually negotiating and measuring.

## Copper, Twinax, and Optical Media

Modern Ethernet spans four distinct physical media classes, each with hard distance, latency, power, and connector constraints.

| Medium | Typical Standards | Max Reach | Power / Latency | Primary Use Case |
|---|---|---|---|---|
| Twisted-pair copper (Cat5e/6/6A/8) | 1000BASE-T, 2.5G/5G/10GBASE-T | 100 m (30 m for Cat8 25G/40G) | High PHY power (2–5 W/port at 10G), ~2–3 µs | Access ports, PoE endpoints, management |
| Passive DAC (Twinax) | 10G/25G/100G/400G CR/CR4 | 1–5 m (shorter at 50G/100G per lane) | Near-zero power (< 0.1 W), sub-nanosecond | Top-of-rack (ToR) server-to-switch |
| Active Optical Cable (AOC) | 10G–400G | 1–100 m | ~1–3 W per end, fixed transceivers | Intra-rack / adjacent-rack high-speed links |
| Multimode Fiber (OM3/OM4/OM5) | 10GBASE-SR, 25GBASE-SR, 100GBASE-SR4/SR1.2 | 70–400 m (standard-dependent) | Low power, 850 nm VCSEL | Data center intra-row / short-reach |
| Single-mode Fiber (OS2 9/125 µm) | 10GBASE-LR, 25GBASE-LR, 100GBASE-LR4/FR4/DR | 500 m – 80+ km | Higher power (1310/1550 nm lasers) | Spine-leaf, campus, metro, DCI |

> [!IMPORTANT]
> Single-mode (OS2, yellow jacket, 9 µm core) and multimode (OM3/OM4 aqua, OM5 lime, 50 µm core) are physically incompatible. Mating an SMF optic to an MMF patch cord causes severe modal dispersion and core-mismatch loss, dropping the link or flooding the interface with FCS errors.

Connector polish also matters on single-mode links: **UPC** (Ultra Physical Contact, blue) and **APC** (Angled Physical Contact, 8° bevel, green) must never be mated together. Mating UPC to APC leaves an air gap that introduces 3–5 dB of insertion loss, high back-reflection, and permanent ferrule damage.

## Optical Transceivers and Link Budgets

Pluggable optics (SFP+, SFP28, QSFP28, QSFP-DD, OSFP) expose real-time telemetry over I2C via **DOM / DDM** (Digital Optical Monitoring / Diagnostics Monitoring, specified in SFF-8472 for SFP and CMIS for 400G/800G). Every optical link must satisfy a **power budget** in each direction independently.

![One direction of an optical link budget](../../images/diagram-optical-budget.svg)

In one direction, the transmitter launches light at $P_{\text{Tx}}$ (dBm), and the fiber plant attenuates it through fiber loss ($\alpha \cdot L$), connector pairs (~0.3–0.5 dB each), and splices (~0.1 dB each). The power arriving at the receiver ($P_{\text{Rx}}$) must sit inside the receiver's operating window:

$$P_{\text{Rx}} = P_{\text{Tx}} - \text{Total Link Loss} \ge S_{\text{Rx}} + \text{Margin}$$

where $S_{\text{Rx}}$ is receiver sensitivity (dBm) and a production design keeps at least **2–3 dB** of margin for aging, temperature drift, and patch-panel dust.

Equally critical is the **upper bound** (receiver overload): connecting a long-reach optic (such as 10GBASE-ER, 40 km, or 10GBASE-ZR, 80 km) across a 2-meter patch cord can exceed the photodiode's maximum input power and saturate or permanently degrade the receiver. Insert fixed optical attenuators (e.g., 5–10 dB) when testing ER/ZR optics back-to-back.

```bash
# Inspect SFP/QSFP transceiver EEPROM, DOM power, temperature, and alarm thresholds
sudo ethtool -m eth0
```

```text
Identifier                                : 0x03 (SFP)
Extended identifier                       : 0x04 (GBIC/SFP defined by 2-wire interface ID)
Connector                                 : 0x07 (LC)
Transceiver codes                         : 0x10 0x00 0x00 0x00 0x00 0x00 0x00 0x00
Transceiver type                          : 10G Ethernet: 10G Base-LR
Length (SMF,km)                           : 10km
Laser wavelength                          : 1310nm
Laser bias current                        : 28.450 mA
Laser output power                        : 0.6120 mW / -2.13 dBm
Receiver signal average optical power     : 0.3890 mW / -4.10 dBm
Module temperature                        : 38.42 degrees C / 101.16 degrees F
Module voltage                            : 3.2910 V
Laser rx power low warning threshold      : 0.0363 mW / -14.40 dBm
Laser rx power low alarm threshold        : 0.0145 mW / -18.39 dBm
```

In this readout, $P_{\text{Tx}}$ is `-2.13 dBm` and $P_{\text{Rx}}$ is `-4.10 dBm`, well above the `-14.40 dBm` low-warning threshold. If `Receiver signal average optical power` drops below `-14.40 dBm` while `Laser output power` on the remote peer is nominal, inspect the fiber path (dirty LC ferrule, tight bend radius, wrong fiber type, or bad patch cord). If `Laser output power` itself is `-40.00 dBm`, the local transmitter laser is disabled (`tx-disable`), failed, or unseated.

## Auto-Negotiation, Duplex, and FEC

At 1000BASE-T and 10GBASE-T, IEEE 802.3 auto-negotiation is mandatory: both sides exchange Fast Link Pulses (FLPs) to agree on speed, duplex, and master/slave clock roles. Forcing speed/duplex on one end of a 1000BASE-T link disables FLP transmission and causes link failure or half-duplex fallback on legacy PHYs.

At 25G, 50G, 100G, and 400G, **Forward Error Correction (FEC)** becomes part of link bring-up:

- **No FEC**: lowest latency, minimal bit-error tolerance (common on very short 10G/25G links).
- **BASE-R / Firecode FEC (Clause 74)**: lightweight FEC used on some 25G/40G links.
- **RS-FEC (Reed-Solomon, Clause 91 / Clause 108 / KP4)**: mandatory on 100GBASE-SR4/LR4/CR4 and 400G PAM4 links; adds ~100–200 ns of latency in exchange for orders-of-magnitude coding gain.

> [!WARNING]
> A FEC mismatch between a Linux NIC and a Top-of-Rack switch (for example, switch set to `rs` while NIC requests `off` or `baser`) prevents PCS block lock. The physical transceiver shows Rx light present (`DOM` looks healthy), yet `ethtool` reports `Link detected: no`.

```bash
# Check current link, advertised modes, and active FEC mode
ethtool eth0
ethtool --show-fec eth0

# Align NIC FEC with switch configuration (example: Reed-Solomon FEC)
sudo ethtool --set-fec eth0 encoding rs
```

## Power over Ethernet (PoE)

PoE delivers DC power (44–57 V) alongside Ethernet data over twisted-pair copper. Modern deployments span four IEEE 802.3 classes:

| Standard | Name | Max PSE Output | Min PD Available | Active Pairs | Typical Devices |
|---|---|---|---|---|---|
| IEEE 802.3af | PoE (Type 1) | 15.4 W | 12.95 W | 2 pairs | VoIP phones, sensors |
| IEEE 802.3at | PoE+ (Type 2) | 30.0 W | 25.5 W | 2 pairs | Wi-Fi 6 APs, PTZ cameras |
| IEEE 802.3bt | PoE++ (Type 3) | 60.0 W | 51.0 W | 4 pairs | Wi-Fi 6E/7 APs, thin clients |
| IEEE 802.3bt | PoE++ (Type 4) | 90.0 W | 71.3 W | 4 pairs | Edge compute, displays, LEDs |

PoE negotiation happens in two stages:
1. **Hardware classification (Layer 1)**: The Power Sourcing Equipment (PSE, e.g., switch) applies a small probe voltage to detect a 25 kΩ signature resistor on the Powered Device (PD), then measures classification current pulses to assign Type 1–4 power limits.
2. **LLDP-MED / 802.3at TLV (Layer 2)**: Once the Ethernet link is up, the PD advertises its exact dynamic power requirement in 0.1 W increments via LLDP, allowing the switch to reclaim unused watts from its total chassis PoE budget.

Common PoE field failures include:
- **Chassis power budget exhaustion**: A 48-port switch with a 740 W PSU cannot run 48 × 30 W devices simultaneously; lower-priority ports stay unpowered.
- **Cable resistance and thermal derating**: 90 W over 4 pairs heats tightly bundled Cat5e/Cat6 cables, increasing DC resistance and voltage drop; use Cat6A (23 AWG) for sustained Type 3/4 loads.
- **Missing LLDP on the PD**: A 30 W+ device that fails to negotiate via LLDP may stay capped at 12.95 W or 25.5 W and brown out under peak radio/CPU load.

## Fault Isolation on Linux and Switches

Follow a strict bottom-up sequence when isolating a suspected Layer 1 fault:

```bash
# 1. Verify carrier, speed, duplex, and auto-negotiation state
ethtool eth0

# 2. Check NIC PHY/MAC error counters (look for non-zero or incrementing values)
ethtool -S eth0 | grep -iE 'crc|err|drop|fec|fcs|symbol|align|link'

# 3. Check kernel interface rx/tx error and carrier transition counters
ip -s -s link show dev eth0

# 4. Run hardware TDR cable diagnostics on supported twisted-pair PHYs
sudo ethtool --cable-test eth0
```

| Symptom | Likely Layer 1 Cause | Verification Command / Action |
|---|---|---|
| No link, DOM Rx power `-40 dBm` | Fiber break, Tx/Rx polarity not crossed, peer admin-down, laser disabled | `ethtool -m eth0`; swap LC polarity clip or test with known-good patch cord |
| No link, DOM Rx power nominal (`-3 dBm`) | Speed/FEC mismatch, wrong wavelength (1310 nm vs 850 nm), unsupported optic | `ethtool --show-fec eth0`; match switch port `speed` and `fec` |
| Link up, rising `rx_crc_errors` / `fcs_errors` | Dirty ferrule, marginal optical budget, crushed copper pair, bad DAC | Clean LC connectors with one-click cleaner; check DOM Rx vs sensitivity; replace DAC |
| Link flaps under traffic | Loose SFP latch, thermal throttling (> 70 °C), failing copper pair, PoE brownout | Inspect `Module temperature` in `ethtool -m`; run `ethtool --cable-test` |
| 1000BASE-T negotiates down to 100 Mbps | Open/shorted pair (pairs 3/4 broken; 100BASE-TX only needs 2 pairs) | `ethtool --cable-test eth0` to locate open/short distance in meters |

> [!TIP]
> Always clean fiber connectors before replacing optics or cabling. Dust on a 9 µm SMF core is the single most common cause of marginal Rx power and intermittent CRC bursts in data centers.

Further reading: [Link Layer and Ethernet](04-link-layer-and-ethernet.md) and [From Signals to Ethernet Frames](14-from-signals-to-frames.md).
