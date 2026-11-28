---
title: '10. Optical DWDM, Coherent Optics, and Ultra Ethernet Transport (UET)'
---

# Optical DWDM, Coherent Optics, and Ultra Ethernet Transport (UET)

Modern AI clusters and multi-region backbones push Ethernet beyond single-building 100G links in two directions at once: **horizontally across metro and long-haul fiber** using **coherent DWDM transceivers (400ZR / 800ZR+)**, and **vertically inside massive GPU fabrics** using **Ultra Ethernet Transport (UET)** to eliminate ECMP hash polarization and PFC deadlocks. Understanding both layers keeps you from treating a fiber span or an AI fabric like a black box.

![Coherent DWDM optical transport and Ultra Ethernet Transport (UET) packet spraying](../../images/diagram-dwdm-coherent-uet.svg)

## Learning goals

By the end of this chapter you can:

- Explain how **DWDM** multiplexes dozens of C-band wavelengths onto a single pair of single-mode fibers using **MUX/DEMUX, ROADMs, and EDFAs**
- Contrast **IM/DD (Direct Detection)** intra-DC optics (`DR4`/`FR4`/`LR4`) with **coherent DSP optics (`400ZR`/`800ZR+`)** and **IPoDWDM**
- Interpret optical line telemetry: **OSNR, chromatic dispersion (CD), PMD, pre-FEC BER, and oFEC/CFEC**
- Describe how **Ultra Ethernet Transport (UET)** replaces static 5-tuple ECMP and PFC pauses with **packet spraying, out-of-order RDMA placement, and receiver-driven congestion control**

## Dense Wavelength Division Multiplexing (DWDM)

A single-mode fiber (SMF, OS2) has enormous optical bandwidth around the **1530–1565 nm C-band**. Instead of lighting one wavelength per fiber pair ("grey" optics like `100G-LR4` or `400G-FR4`), **DWDM** packs 40–96+ independent laser channels ("colors", spaced every **50 GHz, 75 GHz, or 100 GHz** on the ITU-T grid) onto the exact same fiber pair.

### Core Optical Line System Components

| Component | Role in the Path | Operational Notes |
|---|---|---|
| **Transponder / Pluggable Optic** | Converts electrical Ethernet SerDes lanes into a tunable C-band laser channel (`191.3–196.1 THz`) | Traditionally a separate chassis; increasingly a **QSFP-DD / OSFP ZR+** pluggable directly inside a switch/router (**IPoDWDM**) |
| **Optical MUX / DEMUX** | Combines (or separates) dozens of wavelengths passively via arrayed waveguide gratings | Passive insertion loss (~3–5 dB per end); requires strict channel-grid matching |
| **ROADM (Reconfigurable Optical Add-Drop Multiplexer)** | Uses **Wavelength Selective Switches (WSS)** to route, add, or drop specific wavelengths optically without converting to electricity | Enables mesh optical paths and automated restoration around fiber cuts |
| **EDFA (Erbium-Doped Fiber Amplifier)** | Amplifies *all* C-band wavelengths simultaneously in the optical domain every ~80–100 km | Amplifies noise alongside signal (**ASE noise**), steadily lowering **OSNR** across cascaded spans |

## Direct Detection (IM/DD) vs. Coherent Optics (`400ZR` / `800ZR+`)

Data-center optics inside a hall use **Intensity Modulation / Direct Detection (IM/DD)**: the laser toggles between brightness levels (NRZ or PAM4) and a simple photodiode measures power. Beyond ~10–40 km at 400G/800G, **chromatic dispersion (CD)** (different frequencies traveling at slightly different speeds in glass) and **polarization mode dispersion (PMD)** smear PAM4 pulses into unreadable soup.

**Coherent optics** embed a high-speed **DSP (Digital Signal Processor)** and dual-polarization **DP-16QAM / DP-QPSK** phase+amplitude modulation inside the transceiver:

| Property | Grey / IM/DD Optics (`400G-DR4/FR4/LR4`) | Coherent Pluggable (`400ZR` / `400ZR+` / `800ZR+`) |
|---|---|---|
| **Modulation** | PAM4 intensity only | Dual-polarization QPSK / 8QAM / 16QAM (phase + amplitude) |
| **Max Reach** | 500 m (`DR4`) to 10 km (`LR4`) | 80–120 km (`400ZR` DCI) up to 1,000+ km (`ZR+` OpenROADM) |
| **Power / Thermal** | ~8–12 W | ~16–24 W (requires QSFP-DD / OSFP high-power cages) |
| **Dispersion Tolerance** | Very low (needs dispersion compensation past ~10 km) | DSP cancels thousands of ps/nm of CD & PMD electronically |
| **FEC Engine** | IEEE `RS-FEC` | High-gain **CFEC** (`400ZR`) or **oFEC** (OpenFEC for `ZR+`) |

> [!IMPORTANT]
> **IPoDWDM power and cooling check:** Plugging `400ZR` or `800ZR+` optics directly into a leaf/spine switch eliminates external transponder racks, but each optic pulls **18–24 W** and emits **~0 to -10 dBm** per channel. Always verify switch cage thermal ratings, port-to-port power budget, and ROADM input power targets (often adding fixed optical attenuators before a MUX/EDFA).

### Key Optical Telemetry Metrics

When troubleshooting a coherent link (via gNMI / OpenConfig `openconfig-terminal-device` or CLI `show interfaces Ethernet1 transceiver detail`):

- **OSNR (Optical Signal-to-Noise Ratio):** Ratio of signal power to ASE noise in a 0.1 nm bandwidth. `400ZR` (16QAM) typically needs **≥ 20–23 dB OSNR**; dropping to QPSK (`100G`/`200G` mode) survives much lower OSNR over longer spans.
- **Pre-FEC BER vs. Post-FEC Uncorrectable Errors:** Just like intra-DC PAM4 links, coherent links constantly correct bit errors (`pre-FEC BER ~ 1e-3 to 1e-2` is normal for oFEC). Alarm immediately if **post-FEC uncorrectable frames** become non-zero.
- **Chromatic Dispersion (CD, ps/nm) & DGD (ps):** Sudden spikes in PMD/DGD or polarization state changes often indicate aerial fiber wind sway, connector stress, or maintenance splicing on the path.

## Ultra Ethernet Transport (UET): Replacing RoCEv2 + PFC Bottlenecks

As AI clusters scale from thousands to hundreds of thousands of XPUs (and span metro campuses over coherent DWDM), classic **RoCEv2** runs into three structural limits:

1. **In-order delivery rigidity:** Classic InfiniBand/RoCEv2 NICs expect packets of a Queue Pair to arrive **strictly in order**; any out-of-order packet triggers costly Go-Back-N drops/retransmissions. That forces switches to pin each elephant flow to a single ECMP path—causing **hash polarization**.
2. **PFC fragility at scale:** Priority Flow Control (`802.1Qbb`) requires per-hop pause headroom that explodes with distance (impossible across multi-kilometer metro DWDM spans) and risks fabric-wide PFC deadlocks.
3. **Slow DCQCN convergence:** Traditional DCQCN rate-reduction relies on CNP round-trips that lag behind microsecond-scale AI incast bursts.

The **Ultra Ethernet Consortium (UEC)** defines **Ultra Ethernet Transport (UET)** on top of standard Ethernet L2/IPv4/IPv6/UDP to make AI Ethernet fabrics both **multi-path** and **loss-tolerant**:

```text
RoCEv2 (Legacy)                               UET (Ultra Ethernet Transport)
──────────────────────────────────────        ──────────────────────────────────────
• 1 flow = 1 static ECMP path                 • Per-packet entropy spraying across ALL paths
• Out-of-order packet = drop / Go-Back-N      • Out-of-order direct RDMA placement in HBM
• Relies on PFC PAUSE + DCQCN                 • Packet trimming + receiver-driven credit/ECN
• Fails over long metro/WAN distances         • Works seamlessly across DC & metro DWDM spans
```

### UET Protocol Layers and Mechanisms

| UET Sublayer / Feature | Function |
|---|---|
| **Packet Delivery Sublayer (PDS)** | Handles **multi-path packet spraying** (rotating UDP source port / entropy value per packet or flowlet), **selective ACK / SACK bitmaps**, and **out-of-order tracking** without stalling the pipeline |
| **Semantic Sublayer (SES)** | Executes RDMA `WRITE`, `READ`, `ATOMIC`, and tagged message completions out-of-order directly into destination GPU/host memory—only signaling completion once all fragments arrive |
| **Packet Trimming & Fast Telemetry** | Under severe switch congestion, instead of silently dropping an entire 4 KB packet (or triggering PFC), UET-capable switches **trim the payload** down to headers and forward the trimmed packet with an explicit congestion flag—giving the receiver *instantaneous* 1-way loss/congestion notification without waiting for an RTO |
| **Receiver-Driven & Delay-Aware Congestion Control** | Combines **ECN + RTT delay measurements + receiver credit pacing** so senders adjust rates within a single RTT without requiring hop-by-hop lossless PFC |

> [!TIP]
> **Why packet spraying + out-of-order RDMA is transformative:** When every packet of a 400G/800G collective flow sprays evenly across all available spine links, **fabric link utilization rises from ~50–65% (ECMP hash collisions) to >95%** with dramatically lower tail latency—without needing fragile PFC pause tuning.

## Inspecting Coherent Optics and Congestion Signals in Practice

Check coherent transceiver state via Linux `ethtool` (for host NICs) or inspect OpenConfig optical parameters on an IPoDWDM switch:

```bash
# Inspect pluggable module EEPROM/DOM telemetry (CMIS 4.0 / QSFP-DD / OSFP)
sudo ethtool -m eth0

# Check ECN / RoCE / RDMA hardware drop and out-of-order counters
rdma statistic show link mlx5_0/1
```

Example OpenConfig terminal-device telemetry query via `gnmic` against an IPoDWDM switch:

```bash
gnmic -a switch-dci-01:57400 -u admin -p "$PASS" --insecure get \
  --path "/terminal-device/logical-channels/channel[index=1]/otn/state/pre-fec-ber" \
  --path "/terminal-device/logical-channels/channel[index=1]/optical-channel/state/osnr" \
  --path "/terminal-device/logical-channels/channel[index=1]/optical-channel/state/output-power"
```

## Related reading

- [Optics, Switch ASICs, and Lossless AI/ML Fabrics](08-optics-hardware-and-ai-fabrics.md)
- [RoCEv2, Lossless Ethernet, and AI/GPU Fabrics](09-rocev2-lossless-ethernet-and-ai-fabrics.md)
- [ECN and L4S: Explicit Congestion Notification](../06-policy-qos-hardening/06b-ecn-and-l4s.md)
- [Model-Driven Management: YANG, NETCONF and gNMI](../06-security-operations/06-yang-netconf-gnmi.md)
