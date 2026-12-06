---
title: 'Wireless LANs: Radio, Access, and Troubleshooting'
---

# Wireless LANs: Radio, Access, and Troubleshooting

IEEE 802.11 Wireless LANs (Wi-Fi) replace bounded copper and fiber media with a shared, unguided radio frequency (RF) spectrum. Every station within earshot on the same channel shares a single half-duplex collision domain where attenuation, multipath reflections, noise, and co-channel contention directly govern throughput and latency.

![IEEE 802.11 wireless access path from client station through AP radio and CAPWAP or local-bridged uplink to core switching](../../images/diagram-wireless-access.svg)

## RF Physics and Spectrum Allocation

Wi-Fi operates across three unlicensed frequency bands, each trading range and wall penetration for channel count and bandwidth:

| Band | Frequency Range | Non-Overlapping 20 MHz Channels | Propagation Characteristics |
| :--- | :--- | :--- | :--- |
| **2.4 GHz** | `2400–2483.5 MHz` | `3` (`1`, `6`, `11` in US/most regions) | Long range, penetrates drywall/brick well; severely congested |
| **5 GHz** | `5150–5895 MHz` | `25` (16 require DFS radar detection) | Moderate range; clean enterprise workhorse band |
| **6 GHz** | `5925–7125 MHz` | `59` (US/FCC) / `24` (EU/ETSI) | Short range; zero legacy 802.11a/b/g/n/ac interference; WPA3 mandatory |

### Decibels, Link Budgets, and SNR

RF engineers express signal power in **dBm** (decibels relative to `1 mW`, where `0 dBm = 1 mW`, `20 dBm = 100 mW`, and every `+3 dB` doubles power). Received Signal Strength Indicator (**RSSI**) measures raw received power, whereas **Signal-to-Noise Ratio (SNR)** determines achievable modulation:

$$\text{SNR (dB)} = \text{RSSI (dBm)} - \text{Noise Floor (dBm)}$$

- **Noise Floor:** Typically `-92 dBm` to `-95 dBm` in a quiet 20 MHz channel.
- **Channel Bonding Penalty:** Doubling channel width from `20 MHz` to `40 MHz` (or `80 MHz` to `160 MHz`) doubles thermal noise intake, raising the noise floor by **`3 dB`** and reducing SNR by `3 dB` per doubling. Consequently, `80 MHz` or `160 MHz` channels in high-density offices often reduce aggregate capacity due to both lower SNR and **Co-Channel Interference (CCI)**.
- **Target Design Thresholds:** Enterprise voice and real-time video require `-65 dBm` to `-67 dBm` RSSI at the cell edge with **`≥ 25 dB` SNR**.

> [!IMPORTANT]
> Never use `40 MHz` channels in the 2.4 GHz band in multi-AP environments. A `40 MHz` 2.4 GHz channel consumes two-thirds of the entire band, creating severe Adjacent-Channel Interference (ACI) that corrupts frames rather than deferring cleanly under CSMA/CA.

## The 802.11 MAC Layer: CSMA/CA and Airtime

Because a radio cannot transmit and receive simultaneously on the same frequency to detect collisions, 802.11 uses **Carrier Sense Multiple Access with Collision Avoidance (CSMA/CA)**:

1. **Physical Carrier Sense (CCA):** Clear Channel Assessment checks for valid 802.11 preambles (`-82 dBm` threshold) and non-Wi-Fi RF energy (`-62 dBm` threshold).
2. **Virtual Carrier Sense (NAV):** Every frame header carries a `Duration` field specifying how many microseconds the medium will remain busy (including the trailing `SIFS` + `ACK`). Listening stations set their **Network Allocation Vector (NAV)** timer and defer without polling the radio.
3. **IFS and Random Backoff:** After the medium is idle for a **DIFS** (Distributed Inter-Frame Space), stations wait a random number of slot times within a Contention Window (`CWmin` to `CWmax`) before transmitting.
4. **SIFS and Immediate ACK:** Every unicast data frame requires an explicit **ACK** after a **SIFS** (Short Inter-Frame Space, `10–16 µs`). Unacknowledged frames are retried with exponential backoff, rapidly consuming airtime.

### Frame Types and Management Overhead

Every SSID advertised by an AP transmits **Beacon** frames every `102.4 ms` (`100 TU`) at the lowest basic data rate (e.g., `6 Mbps` or `12 Mbps` in 5 GHz). Advertising 8 SSIDs across 3 APs on the same channel consumes over 25% of total airtime purely on beacon management traffic. Keep SSIDs to `2–3` per radio and disable legacy `802.11b` rates (`1, 2, 5.5, 11 Mbps`).

## Association and the 4-Way Handshake

Before passing IP traffic, a client station (`STA`) completes three phases:

1. **Discovery:** Passive listening for AP `Beacons` or active `Probe Request` / `Probe Response` exchanges.
2. **Authentication:** Open System authentication (for WPA2-PSK/Enterprise) or Simultaneous Authentication of Equals (**SAE**, Dragonfly handshake) for WPA3-Personal to prevent offline dictionary attacks.
3. **Association & 4-Way Handshake:** After `Association Request/Response`, the STA and AP derive a **Pairwise Master Key (PMK)** (from PSK/SAE or RADIUS/EAP-TLS in WPA2/WPA3-Enterprise) and execute an **EAPOL-Key 4-Way Handshake** to generate the **Pairwise Transient Key (PTK)** for unicast encryption and **Group Temporal Key (GTK)** for broadcast/multicast traffic.

## Enterprise WLAN Architectures

| Architecture | Control Plane | Data Plane | Best Fit |
| :--- | :--- | :--- | :--- |
| **Autonomous AP** | Local per-AP config | Bridged directly to local switch VLAN | Small offices (`< 5` APs) |
| **Controller-Based (CAPWAP)** | Centralized WLC | Tunneled (`UDP 5246/5247`) to WLC | Campus needing centralized L3 mobility or strict tunnel inspection |
| **Distributed / Cloud-Managed** | Cloud / Virtual Controller | Local switching at the AP's PoE switch port | Modern campuses (`2.5G/5G/10G` AP uplinks avoiding WLC bottlenecks) |

> [!NOTE]
> In CAPWAP-tunneled deployments, remember that the `50+` byte CAPWAP+DTLS header reduces effective path MTU between the AP and the Wireless LAN Controller. Ensure the transport network between APs and WLCs supports `MTU >= 1600` (or `9000` jumbo frames) so client `1500`-byte frames do not fragment at the AP.

## Linux Wireless Diagnostics and Failure Modes

On Linux clients, `iw` and `wpa_cli` expose exact PHY rates, signal levels, and retry counters:

```bash
# Inspect current AP association, RSSI, TX/RX MCS bitrate, and retry counts
iw dev wlan0 link
iw dev wlan0 station dump

# Stream real-time roam, scan, and deauth reason codes
iw event -t -f

# Check 802.11 regulatory domain and available 5/6 GHz channels
iw reg get
iw phy phy0 channels
```

To capture raw 802.11 management and control frames (Beacons, Probes, Deauths, EAPOL) with Radiotap signal/channel metadata, create a dedicated monitor interface:

```bash
iw phy phy0 interface add mon0 type monitor
ip link set mon0 up
iw dev mon0 set channel 36 HT20
tcpdump -i mon0 -e -s 0 -w wifi-capture.pcapng
```

### Common Production Failure Modes

- **Sticky Clients:** Clients control roaming decisions. If an AP transmits at maximum power (`23 dBm`) while a smartphone transmits at `14 dBm`, the phone hears the AP clearly and refuses to roam, even though its upstream packets cannot reach the AP. Match AP transmit power to client capabilities (`11–17 dBm` in 5 GHz) and enable `802.11k/v` neighbor reports.
- **Hidden Node Problem:** Two clients on opposite sides of an AP cannot hear each other's transmissions, causing collisions at the AP receiver and high `tx retries` in `iw station dump`. Enable **RTS/CTS** threshold tuning or MU-OFDMA scheduling (Wi-Fi 6/7) to eliminate contention collisions.
- **DFS Radar Eviction:** Channels `52–64` and `100–144` in 5 GHz require Dynamic Frequency Selection (DFS). If an AP detects a weather or airport radar pulse, it must vacate the channel within `10` seconds (`Channel Switch Announcement`), dropping real-time calls if no non-DFS backup channel is pre-scanned.
