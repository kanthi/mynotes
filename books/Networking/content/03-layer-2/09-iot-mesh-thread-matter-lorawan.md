---
title: '09. IoT & Low-Power Networking: 802.15.4, 6LoWPAN, Thread, Matter, and LoRaWAN'
---

# IoT & Low-Power Networking: 802.15.4, 6LoWPAN, Thread, Matter, and LoRaWAN

Battery-powered door locks, environmental sensors, smart meters, and soil probes cannot run a chatty 2.4/5 GHz Wi-Fi radio or burn milliwatts polling DHCP every few minutes. Instead, constrained IoT networks trade megabits per second for **multi-year coin-cell battery life**, **self-healing mesh routing** (**IEEE 802.15.4 + 6LoWPAN + Thread + Matter**), or **multi-kilometer sub-GHz range** (**LoRaWAN**).

![Thread and Matter IPv6 mesh versus LoRaWAN LPWAN architecture](../../images/diagram-iot-thread-lorawan.svg)

## Learning goals

By the end of this chapter you can:

- Compare **Wi-Fi**, **BLE**, **Thread/Matter (802.15.4)**, and **LoRaWAN** across range, payload size, power budget, and IP support
- Explain how **6LoWPAN** fits 1280-byte minimum IPv6 packets onto **127-byte IEEE 802.15.4** frames via header compression and fragmentation
- Trace how **Thread** forms a self-healing IPv6 mesh and how **Matter** runs end-to-end encrypted application control across **Border Routers**
- Explain **LoRaWAN** Spreading Factors (`SF7`–`SF12`), Adaptive Data Rate (ADR), Class A/B/C duty cycles, and dual-key (`NwkSKey`/`AppSKey`) security

## Protocol Selection Matrix

| Technology | Spectrum & PHY | Topology | Max PHY Payload | Typical Range | Native IP? | Best Fit |
|---|---|---|---|---|---|---|
| **Wi-Fi (802.11)** | 2.4 / 5 / 6 GHz | Star (AP) | 1500+ B | 20–70 m | Yes (IPv4/IPv6) | Cameras, laptops, mains-powered devices |
| **Bluetooth Low Energy (BLE)** | 2.4 GHz (GFSK) | Point-to-point / Mesh | 27–251 B | 10–30 m | Rarely (GATT) | Wearables, beacons, Matter onboarding |
| **Thread (802.15.4)** | 2.4 GHz (O-QPSK) | Self-healing IPv6 mesh | **127 B** | 10–100 m/hop | **Yes (6LoWPAN IPv6)** | Smart home/building sensors, locks, HVAC |
| **Zigbee (802.15.4)** | 2.4 GHz / sub-GHz | Mesh (non-IP) | 127 B | 10–100 m/hop | No (requires app hub) | Legacy smart lighting & home automation |
| **LoRaWAN** | Sub-GHz (868/915 MHz CSS) | Star-of-stars | **11–242 B** | **2–15 km** | No (binary frames) | Agriculture, utility meters, remote industrial |

## IEEE 802.15.4 and 6LoWPAN: Squeezing IPv6 into 127 Bytes

**IEEE 802.15.4** is designed for ultra-low-power radios (250 kbps at 2.4 GHz, ~10–15 mW TX). Its maximum physical frame size is only **127 bytes**—leaving roughly **81–102 bytes** after MAC headers and AES-CCM-128 security.

Compare that with IPv6, whose header alone is **40 bytes** (plus 8 bytes for UDP) and whose minimum link MTU is **1280 bytes**! **6LoWPAN (RFC 6282 / RFC 4944)** bridges this gap with two mechanisms:

1. **IPHC Header Compression:** Eliminates redundant IPv6 and UDP fields (version, traffic class, flow label, and prefixes derivable from the mesh link-local or mesh-local context), shrinking a 48-byte IPv6+UDP header down to **2–7 bytes**.
2. **Link-Layer Fragmentation:** Splits larger IPv6 payloads (up to 1280 bytes, such as DTLS handshakes or Matter certificates) across multiple 127-byte 802.15.4 frames and reassembles them at the next hop (or end-to-end in route-over meshes).

## Thread and Matter: IPv6 Mesh Meets Standard Smart Devices

Historically, **Zigbee** required proprietary vendor bridges (a Hue bridge, an Aqara hub) because Zigbee devices did not speak IP. **Thread** and **Matter** solve this cleanly by separating the **IPv6 network transport (Thread)** from the **application layer (Matter)**:

### How Thread Works

- **No single point of failure:** Every mains-powered device (light switch, outlet, Border Router) can act as a **Thread Router** (up to 32 active routers per partition), automatically electing one **Leader** to manage router IDs and mesh topology using **MLE (Mesh Link Establishment)** and distance-vector routing.
- **Sleepy End Devices (SEDs):** Battery sensors attach as **Children** to a parent Router and keep their radios asleep 99% of the time, waking briefly to poll buffered packets.
- **Thread Border Router:** Unlike a proprietary translation hub, a **Thread Border Router** (e.g., an Apple TV, HomePod, Nest Hub, or Linux `otbr-agent` on a Raspberry Pi) is a **pure Layer 3 IPv6 router**. It bridges Thread's 6LoWPAN interface (`wpan0`) to Wi-Fi/Ethernet, advertises an off-mesh IPv6 prefix via ICMPv6 Router Advertisements (`SLAAC`), and runs an **SRP (Service Registration Protocol) / mDNS proxy** so Wi-Fi controllers can discover Thread devices via standard DNS-SD.

### How Matter Works on Top

**Matter** runs directly over **IPv6 (UDP + TCP)**—meaning the exact same Matter protocol operates identically over **Wi-Fi**, **Ethernet**, and **Thread**:

1. **Commissioning (BLE + PASE):** A phone scans a QR code, connects briefly over **BLE**, and uses **PASE (Password-Authenticated Session Establishment)** to hand the device Wi-Fi or Thread credentials and a **Node Operational Certificate (NOC)**.
2. **Operational Control (CASE + CoAP/Interaction Model):** Controllers authenticate mutually with **CASE (Certificate-Authenticated Session Establishment)** using the fabric's X.509 PKI and send encrypted local commands directly over IPv6—with **zero cloud dependency** required for local operation.

> [!WARNING]
> **IPv6 & mDNS VLAN trap:** Matter and Thread Border Routers rely heavily on **IPv6**, **ICMPv6 Router Advertisements**, and **mDNS (`ff02::fb`)**. Putting your phone on an IPv4-only corporate VLAN while isolating IoT devices behind a VLAN without an mDNS reflector or IPv6 prefix delegation (`DHCPv6-PD`) breaks Matter discovery and local Thread control completely.

## LoRaWAN: Multi-Kilometer Battery Telemetry

When sensors sit kilometers away in fields, basements, or pipelines with no power or Wi-Fi, **LoRaWAN** uses **Chirp Spread Spectrum (CSS)** modulation in unlicensed sub-GHz ISM bands (**868 MHz** in EU, **915 MHz** in US, **923 MHz** in APAC) to decode signals **20 dB below the noise floor**.

### Spreading Factors (`SF7`–`SF12`) and Airtime Trade-Offs

| Spreading Factor | Bitrate (125 kHz BW) | Max Payload (EU868) | Time-on-Air (20B) | Range & Battery Cost |
|---|---|---|---|---|
| **`SF7`** | ~5,470 bps | 222 bytes | ~56 ms | Shortest range, highest throughput, lowest battery draw |
| **`SF10`** | ~980 bps | 51 bytes | ~370 ms | Medium-long range, moderate airtime |
| **`SF12`** | ~250 bps | 51 bytes | **~1,480 ms** | Maximum range (10–15 km), huge battery & duty-cycle cost |

**ADR (Adaptive Data Rate)** allows the Network Server to instruct stationary nodes with strong RSSI/SNR to step down from `SF12` to `SF7`, preserving battery life and spectrum capacity.

### Star-of-Stars Architecture & Device Classes

- **Gateways are dumb RF-to-IP packet forwarders:** An end node broadcasts LoRa chirps; *every* nearby gateway hears them and forwards them over Ethernet/LTE (`UDP` Packet Forwarder or Semtech Basics Station WebSockets) to a central **Network Server** (e.g., ChirpStack, The Things Stack). The Network Server **deduplicates** identical frames and picks the best gateway for any downlink.
- **Device Classes:**
  - **Class A (All devices, lowest power):** Node sleeps continuously, wakes to transmit an uplink, and opens two brief receive windows (`RX1` at 1 s, `RX2` at 2 s) for downlinks.
  - **Class B (Beacon-synchronized):** Opens periodic scheduled ping slots for predictable downlink latency.
  - **Class C (Mains-powered):** Keeps RX window open almost continuously for near-instant downlinks.
- **Split Trust Security (AES-128):**
  - **`NwkSKey` (Network Session Key):** Verifies the **MIC (Message Integrity Code)** and decrypts MAC commands at the Network Server.
  - **`AppSKey` (Application Session Key):** Encrypts the actual sensor payload **end-to-end** between the end node and the Application Server—meaning even the Network Server operator cannot read application telemetry!

> [!CAUTION]
> **Regional duty-cycle & dwell-time limits:** Unlicensed sub-GHz bands are legally capped (e.g., **1% duty cycle** in EU868, **400 ms max dwell time** per channel in US915). Never design a LoRaWAN application that polls sensors every 10 seconds or sends heavy confirmed-uplink ACKs—downlinks block gateway transmission capacity for all nearby devices!

## Inspecting Thread and LoRaWAN Traffic Locally

On a Linux **OpenThread Border Router** (`otbr-agent`), inspect the Thread mesh topology, IPv6 prefixes, and neighbor link quality directly via `ot-ctl`:

```bash
# Show Thread role (leader/router/child), RLOC16, and mesh-local IPv6 addresses
sudo ot-ctl state
sudo ot-ctl ipaddr

# Inspect neighbor table (LQI, RSSI, and link-quality counters) and Thread routing table
sudo ot-ctl neighbor table
sudo ot-ctl router table

# Observe 6LoWPAN / IPv6 packets on the Border Router interface
sudo tcpdump -i wpan0 -nn -vv
```

## Related reading

- [Wireless LANs: Radio, Access, and Troubleshooting](06-wireless-lan-fundamentals.md)
- [4G/5G Packet Core, GTP-U, Network Slicing, and Private 5G](08-cellular-5g-core-and-private-lte.md)
- [IPv6 Essentials](../02-networking-foundations/06-ipv6-essentials.md)
- [mDNS and DNS-SD: Zero-Conf Service Discovery](../04-network-services/24-mdns-dns-sd-service-discovery.md)
