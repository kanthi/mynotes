---
title: 'Wi-Fi 6, 6E, 7 and Enterprise Roaming'
---

# Wi-Fi 6, 6E, 7 and Enterprise Roaming

Modern enterprise wireless networks shift from best-effort contention to deterministic, scheduled multi-user access while preserving sub-50 ms voice and video roaming across hundreds of access points. Wi-Fi 6 (IEEE 802.11ax), Wi-Fi 6E (extending 802.11ax into 6 GHz), and Wi-Fi 7 (IEEE 802.11be) overhaul both the PHY and MAC layers, while 802.11k/v/r and 802.1X/RadSec govern fast, authenticated mobility.

![Enterprise Wi-Fi 6E and Wi-Fi 7 multi-band access point architecture with 802.11r/k/v roaming and RADIUS/802.1X authentication](../../images/diagram-wireless-access.svg)

## Wi-Fi 6 and 6E (IEEE 802.11ax)

Prior Wi-Fi generations (802.11a/n/ac) allocated an entire `20–160 MHz` channel to a single station per transmission opportunity, wasting spectrum whenever clients sent small VoIP, ACK, or IoT frames. Wi-Fi 6 introduces cellular-inspired scheduling:

- **UL/DL OFDMA (Orthogonal Frequency-Division Multiple Access):** Subdivides a channel into **Resource Units (RUs)** as narrow as `2 MHz` (`26` subcarriers). Using Trigger Frames, an AP simultaneously schedules up to `9` clients inside a single `20 MHz` frame (or `37` inside `80 MHz`), slashing contention overhead.
- **MU-MIMO (Multi-User MIMO):** Supports up to `8x8` spatial streams in both Uplink and Downlink when clients are spatially separated.
- **1024-QAM:** Increases peak data rate by `25%` over 802.11ac's `256-QAM`, requiring `≥ 35 dB` SNR at short range.
- **BSS Coloring and Spatial Reuse:** Inserts a 6-bit **BSS Color** into the PHY preamble. If a station hears an Overlapping BSS (OBSS) transmission with a different color below the `OBSS_PD` threshold (typically `-72 dBm` to `-62 dBm`), it can transmit concurrently instead of deferring.
- **Target Wake Time (TWT):** Negotiates explicit wake schedules between AP and client, allowing battery-powered devices to sleep for seconds or hours between scheduled RUs without missing buffered frames.

### The 6 GHz Band (Wi-Fi 6E and 7)

Opening `5925–7125 MHz` provides up to `1200 MHz` of clean spectrum (59 `20 MHz` channels, 29 `40 MHz`, 14 `80 MHz`, or 7 `160 MHz` channels in FCC regions) with zero legacy `802.11a/b/g/n/ac` clients.

- **Mandatory Security:** WPA3 (SAE or Enterprise) and Protected Management Frames (**PMF / 802.11w**) are mandatory; WPA2 and open unencrypted SSIDs (without OWE Opportunistic Wireless Encryption) are prohibited.
- **Discovery via RNR and PSC:** Scanning 59 channels takes too long for mobile clients. APs advertise 6 GHz neighbors inside **Reduced Neighbor Report (RNR)** elements within their 2.4/5 GHz beacons, and standalone 6 GHz discovery concentrates on **Preferred Scanning Channels (PSC)**—every fourth `20 MHz` channel (`5, 21, 37, 53, ...`).
- **Power Classes:** **Low Power Indoor (LPI)** operates indoors without coordination at `5 dBm/MHz` (`18 dBm` on 20 MHz, `24 dBm` on 80 MHz) with integrated antennas. **Standard Power (SP)** permits up to `36 dBm` EIRP (outdoor or connectorized APs) only after querying an **Automated Frequency Coordination (AFC)** database to protect incumbent 6 GHz microwave links.

## Wi-Fi 7 (IEEE 802.11be)

Wi-Fi 7 targets deterministic low latency and multi-gigabit throughput over Wi-Fi 6E:

- **320 MHz Channels & 4096-QAM:** Doubles peak channel width in 6 GHz (`3` non-overlapping `320 MHz` channels in the US) and boosts modulation to 12 bits per symbol (`4096-QAM`, requiring `> 40 dB` SNR).
- **Multi-Link Operation (MLO):** Allows a client and AP (Multi-Link Device, MLD) to associate across multiple bands (`5 GHz + 6 GHz`, or `2.4 + 5 + 6 GHz`) under a single MAC address:
  - **STR (Simultaneous Transmit and Receive):** Independent radios transmit/receive concurrently across bands, aggregating bandwidth and cutting tail latency.
  - **EMLSR (Enhanced Multi-Link Single Radio):** Common in smartphones—a single radio listens on two bands and dynamically switches its full spatial-stream chain to whichever band becomes idle first.
- **Preamble Puncturing:** If a `20 MHz` sub-channel inside an `80/160/320 MHz` channel is occupied by radar or a narrowband interferer, Wi-Fi 7 punctures out that `20 MHz` slice and transmits across the remaining contiguous RUs rather than falling back to `20 MHz`.

## Enterprise Roaming: 802.11k, 802.11v, and 802.11r

Real-time voice and video tolerate at most `50 ms` of roaming interruption. A full 802.1X/EAP-TLS authentication over RADIUS takes `150–400 ms`—far too slow for seamless handoff. Enterprise WLANs combine three IEEE amendments:

| Standard | Name | Mechanism |
| :--- | :--- | :--- |
| **802.11k** | Radio Resource Measurement | AP provides a **Neighbor Report** listing nearby BSSIDs and channels so the client skips blind off-channel scanning. |
| **802.11v** | BSS Transition Management (BTM) | AP advises a sticky or overloaded client to roam to a specific better BSSID (`BTM Request`). |
| **802.11r** | Fast BSS Transition (FT) | Pre-distributes derived Pairwise Master Keys (`PMK-R0` -> `PMK-R1`) across APs so the client completes key derivation in the `Auth/Reassoc` frames (`4` frames) without contacting the RADIUS server. |

### 802.11r Key Hierarchy and Modes

In 802.11r, the **R0KH** (PMK-R0 Key Holder, usually the controller or lead AP) derives per-AP **PMK-R1** keys for neighboring **R1KHs** (target APs):

- **Over-the-Air FT:** Client sends `FT Authentication Request` directly to the target AP over RF.
- **Over-the-DS FT:** Client sends `FT Action` frames through its *current* AP over the wired Distribution System (DS) to reserve resources at the target AP before switching radios.

> [!WARNING]
> Legacy IoT devices and older Windows/Linux supplicants sometimes fail to associate when `802.11r` (FT) is advertised in the same SSID alongside standard WPA2-Enterprise (`AKM 00-0F-AC:1`). Use **Adaptive 11r** (which hides FT IEs from non-supporting clients) or isolate legacy devices onto a dedicated SSID without FT, relying on **OKC (Opportunistic Key Caching)** or **PMKID caching** instead.

## Infrastructure: 802.1X, RadSec, and mGig PoE

Enterprise authentication relies on **WPA2/WPA3-Enterprise (802.1X)** with **EAP-TLS** (mutual X.509 certificate authentication, eliminating password/MSCHAPv2 vulnerabilities). Modern cloud-managed APs communicate with cloud RADIUS servers over **RadSec (RADIUS over TLS, TCP `2083`, RFC 6614)** instead of legacy UDP `1812` + IPsec.

On the wired edge, Wi-Fi 6E/7 APs require:

- **Multi-Gigabit Ethernet (`2.5G` / `5G` / `10GBASE-T`):** Prevents the wired uplink from bottlenecking aggregate `6 GHz + 5 GHz` wireless throughput.
- **PoE++ (`IEEE 802.3bt` Type 3 `60W` or Type 4 `90W`):** Required to power tri-band (`2.4 + 5 + 6 GHz`) `4x4` radios simultaneously. Insufficient PoE (`802.3at` `30W`) forces APs to silently disable the `6 GHz` radio or downgrade to `2x2` spatial streams.

## Troubleshooting Roaming on Linux

Inspect client capabilities, 802.11r/k/v support, and live roaming transitions using `iw` and `wpa_cli`:

```bash
# Verify negotiated PHY mode (HE = Wi-Fi 6, EHT = Wi-Fi 7), channel width, and MLO links
iw dev wlan0 link

# Inspect wpa_supplicant BSS transition and FT roaming events
wpa_cli -i wlan0 status
journalctl -u wpa_supplicant -f | grep -E "SME:|FT:|WNM:|CTRL-EVENT"
```

### Common Enterprise Roaming Failures

- **PMF Mismatch:** Setting PMF (`802.11w`) to *Required* on a `5 GHz` WPA2 SSID breaks older clients; setting it to *Disabled* breaks `6 GHz` WPA3 roaming. Enable **PMF Optional (Capable)** on `2.4/5 GHz` WPA2/WPA3 transition SSIDs, and **PMF Required** on dedicated WPA3 `6 GHz` SSIDs.
- **802.11r Over-the-DS Blocked by Firewall:** Over-the-DS FT requires AP-to-AP unicast/multicast control traffic (`UDP` or L2 EtherType `0x890d`) between R1KHs on the wired management VLAN. Blocking inter-AP traffic on access switch ACLs breaks Over-the-DS roams.
- **LPI vs. Standard Power Coverage Holes:** Because `6 GHz` attenuates faster through concrete and glass than `5 GHz`, designing AP density for `5 GHz` leaves `6 GHz` dead zones where clients constantly bounce between `5 GHz` and `6 GHz` (or fail MLO). Place APs at `12–15 m` spacing for contiguous `6 GHz` `-67 dBm` coverage.
