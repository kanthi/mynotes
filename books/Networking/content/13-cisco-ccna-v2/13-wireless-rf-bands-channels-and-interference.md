# Lesson 13 — Wireless RF, Bands, Channels and Interference

## Why this matters on the exam

Wireless questions test RF fundamentals (2.4 / 5 / 6 GHz), non-overlapping channels (`1, 6, 11`), dBm math (`+3 dB = 2×`, `+10 dB = 10×`), SNR, CSMA/CA, and channel-width trade-offs.

## A radio wave in five numbers

- **Frequency (Hz):** Cycles per second (`2.4 GHz`, `5 GHz`, `6 GHz`). Higher frequency carries more data but attenuates faster through walls.
- **Amplitude / Power (mW or dBm):** Signal strength.
- **Wavelength:** Shorter at higher frequencies.
- **Channel Width (MHz):** `20`, `40`, `80`, or `160 MHz`—wider channels double throughput but halve available non-overlapping channels and raise noise floor.
- **SNR (Signal-to-Noise Ratio, dB):** Difference between received signal and background noise (`RSSI - Noise Floor`). Target **≥25 dB** for reliable data and voice.

## dBm without a calculator

Memorize the **Rules of 3 and 10** anchored at **`0 dBm = 1 mW`**:
- **`+3 dB`** = **double** the power (`×2`); **`-3 dB`** = **half** the power (`÷2`).
- **`+10 dB`** = **10×** the power; **`-10 dB`** = **1/10th** the power.
- Example: `20 dBm = 100 mW` (`0 + 10 + 10`). `17 dBm = 50 mW` (`20 - 3`). `23 dBm = 200 mW` (`20 + 3`).

## Signal and noise

- **RSSI:** Received signal strength (e.g., `-55 dBm` is strong; `-67 dBm` is the classic enterprise edge threshold for voice; `-80 dBm` is weak).
- **Noise floor:** Background RF energy (typically `-90` to `-95 dBm`). If signal is `-65 dBm` and noise is `-92 dBm`, **SNR = `27 dB`** (healthy).

## What walls do to a wave

RF waves experience **absorption** (drywall, concrete, water, human bodies), **reflection** (metal cabinets, mirrors, low-E glass), **refraction** (bending through dense media), **diffraction** (bending around corners), and **scattering** (rough surfaces).

## Three bands

| Band | Channels (20 MHz) | Range / Penetration | Interference |
|---|---|---|---|
| **2.4 GHz** | Only **3** non-overlapping (`1, 6, 11`) | Best wall penetration | Crowded (Bluetooth, microwaves, neighbors) |
| **5 GHz** | Up to **25** non-overlapping (some DFS) | Moderate | Low; enterprise workhorse |
| **6 GHz (Wi-Fi 6E/7)** | Up to **59** non-overlapping (US) | Shortest range | Cleanest (no legacy Wi-Fi 4/5 clients) |

## Why only 1, 6 and 11

In 2.4 GHz, channel centers sit `5 MHz` apart, while each Wi-Fi channel is `22 MHz` wide. Using adjacent channels (e.g., `1` and `3`) causes **Adjacent-Channel Interference (ACI)**—corrupting frames without polite backoff. Using **`1`, `6`, and `11`** avoids overlap completely so APs share cleanly via Co-Channel Contention.

## Wider channels

Bonding two 20 MHz channels into `40 MHz` (or `80 MHz`) increases peak PHY rate, but in high-density offices it creates co-channel overlap between neighboring APs. Enterprise 5 GHz designs commonly use **20 MHz or 40 MHz** channels, reserving 80/160 MHz for 6 GHz or low-density areas.

## Wi-Fi generations

| Marketing Name | IEEE Standard | Bands | Key Features |
|---|---|---|---|
| Wi-Fi 4 | `802.11n` | 2.4 / 5 GHz | MIMO, channel bonding |
| Wi-Fi 5 | `802.11ac` | 5 GHz only | MU-MIMO (downlink), 80/160 MHz |
| Wi-Fi 6 / 6E | `802.11ax` | 2.4 / 5 / 6 GHz | OFDMA, bidirectional MU-MIMO, BSS Coloring |
| Wi-Fi 7 | `802.11be` | 2.4 / 5 / 6 GHz | 320 MHz channels, Multi-Link Operation (MLO) |

## Wi-Fi shares the air

Wi-Fi is **half-duplex** and uses **CSMA/CA (Carrier Sense Multiple Access with Collision Avoidance)**—listening before transmitting, waiting a random backoff timer, and requiring an explicit Layer 2 **ACK** for every unicast frame.

## Let the controller choose

Cisco WLC **RRM (Radio Resource Management)** continuously scans neighboring APs and interference to automatically tune channel assignments (DCA) and transmit power (TPC).

### Use case: no Wi-Fi at breakfast

Every morning at 8:30 AM, NetCo's breakroom laptops drop Wi-Fi for 90 seconds. Spectrum analysis shows a massive noise spike across 2.4 GHz whenever the commercial microwave runs—crushing SNR below 5 dB. Moving corporate SSIDs to **5 GHz** (and band-steering clients off 2.4 GHz) eliminates the daily outage.

## Summary

Reliable Wi-Fi comes from clean SNR (≥25 dB), non-overlapping channels (`1, 6, 11` on 2.4 GHz; 20/40 MHz on 5 GHz), and RRM power/channel control.

## Key Takeaways

- `0 dBm = 1 mW`; `+3 dB` doubles power, `+10 dB` multiplies power by 10.
- Use only channels **1, 6, and 11** in 2.4 GHz to prevent Adjacent-Channel Interference.
- Wi-Fi is half-duplex and uses **CSMA/CA** (not Ethernet's CSMA/CD).

## Exercise

### Exercise 13 — Plan the channels of an office

1. In Packet Tracer, place three **Access Points (`AP-PT` or `LAP-PT`)** across an office floorplan.
2. Assign them non-overlapping 2.4 GHz channels **1**, **6**, and **11** so no two adjacent APs share a channel, and connect two laptops (`Wireless0`) to verify association and roaming between cells.

## Quiz

### Quiz 13 — Wireless RF

1. What is `17 dBm` in milliwatts (using the Rules of 3 and 10)?
   - A. 17 mW
   - B. 50 mW
   - C. 100 mW
   - D. 200 mW
2. Which three 2.4 GHz channels are non-overlapping in North America and most of the world?
   - A. 1, 5, 10
   - B. 1, 6, 11
   - C. 2, 7, 12
   - D. 3, 6, 9
3. What medium-access method does 802.11 Wi-Fi use?
   - A. CSMA/CD
   - B. CSMA/CA
   - C. Token Passing
   - D. Full-duplex switching
4. A client has RSSI `-62 dBm` and noise floor `-90 dBm`. What is the SNR?
   - A. `28 dB`
   - B. `-28 dB`
   - C. `152 dB`
   - D. `62 dB`

### Quiz 13 — Answer key and explanations

1. **B** — `0 dBm = 1 mW` → `20 dBm = 100 mW` → `17 dBm` (`-3 dB`) = `50 mW`.
2. **B** — Channels 1, 6, and 11 have 25 MHz center separation, preventing overlap of 22 MHz channels.
3. **B** — Wi-Fi cannot detect collisions while transmitting, so it uses Collision Avoidance (CSMA/CA) with explicit ACKs.
4. **A** — `SNR = RSSI - Noise = (-62) - (-90) = 28 dB`.
