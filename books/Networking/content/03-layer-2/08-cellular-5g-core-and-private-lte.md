---
title: '08. 4G/5G Packet Core, GTP-U, Network Slicing, and Private 5G'
---

# 4G/5G Packet Core, GTP-U, Network Slicing, and Private 5G

Enterprise networks no longer stop at Wi-Fi access points. Factories, ports, hospitals, and campuses increasingly deploy **Private LTE / Private 5G (CBRS / local spectrum)** alongside carrier 5G WAN uplinks. To troubleshoot a cellular device that cannot reach a corporate server—or to integrate a Private 5G core into your existing VRF and BGP topology—you need to trace the packet path from **RAN → GTP-U tunnel → UPF → Data Network (DN)**.

![5G Standalone control plane and GTP-U user-plane path](../../images/diagram-5g-packet-core-upf.svg)

## Learning goals

By the end of this chapter you can:

- Map 4G EPC components (`eNodeB`, `MME`, `SGW`, `PGW`) to the **5G Standalone (SA)** Service-Based Architecture (`gNodeB`, `AMF`, `SMF`, `UPF`)
- Trace how user IP packets are encapsulated in **GTP-U (`UDP/2152`)** with **TEIDs** and **5QI QoS Flow Identifiers (QFIs)**
- Explain how **Network Slicing (`S-NSSAI`)** isolates traffic across radio, transport, and core planes
- Design **Private 5G / Local Breakout (MEC)** architectures integrating a UPF `N6` interface into enterprise VLANs, VRFs, and firewalls

## 4G LTE EPC vs. 5G Standalone (SA) Core

5G separates **Control Plane** and **User Plane (CUPS)** cleanly from day one and replaces point-to-point legacy interfaces with an HTTP/2 + JSON **Service-Based Architecture (SBA)** inside the control plane:

| Role | 4G LTE (EPC) | 5G Standalone (5GC) | Protocol / Interface |
|---|---|---|---|
| **Radio Base Station** | eNodeB | **gNodeB** (split into RU / DU / CU) | `Uu` radio air interface |
| **Access & Mobility Control** | **MME** | **AMF** (Access & Mobility Management) | `N1` (UE NAS), `N2` (gNB ↔ AMF over **SCTP**) |
| **Session & IPAM Control** | SGW-C / PGW-C | **SMF** (Session Management Function) | `N11` (HTTP/2 SBA), `N4` (**PFCP over UDP/8805**) |
| **Subscriber Auth & Policy** | HSS / PCRF | **AUSF / UDM / PCF** | SIM/eSIM (`SUPI`, `5G-AKA`) |
| **Data-Plane Router / Anchor** | SGW-U / **PGW-U** | **UPF** (User Plane Function) | `N3` (**GTP-U over UDP/2152**), `N6` (IP to Data Network) |

> [!NOTE]
> **5G NSA vs. 5G SA:** Many early public carrier rollouts used **5G Non-Standalone (NSA)**—a 5G radio bolted onto a 4G LTE EPC core for extra downlink speed. **Network slicing**, ultra-low-latency local UPF breakout, and clean enterprise Private 5G require **5G Standalone (SA)**.

## Tracing a Packet Through the 5G Data Plane (`N3` / `GTP-U` / `N6`)

When a 5G phone, AGV robot, or ruggedized scanner connects and sends an IP packet to `10.20.30.50`:

1. **PDU Session Establishment (Control Plane):**
   - The UE authenticates using its SIM/eSIM identity (`SUPI`, encrypted over the air as `SUCI`) via `gNodeB → AMF → AUSF/UDM`.
   - The UE requests a **PDU Session** for a specific **DNN (Data Network Name)** (analogous to 4G's APN, e.g., `corp.robotics`) and **Slice (`S-NSSAI`)**.
   - **SMF** allocates a UE IP (`10.45.0.12`), assigns a **TEID (Tunnel Endpoint Identifier)** on both the gNodeB and UPF, and pushes forwarding + QoS rules down to the **UPF** over **N4 (PFCP, UDP/8805)**.
2. **Uplink Packet Encapsulation (`UE → gNodeB → UPF`):**
   - Over the `Uu` radio link, the inner IP packet is tagged with a **QFI (QoS Flow Identifier)** inside the **SDAP** header and ciphered at **PDCP**.
   - The **gNodeB** strips the radio layers and wraps the raw inner IP packet inside **GTP-U (GPRS Tunneling Protocol – User Plane)**:

```text
+---------------+-------------+------------+----------------------+-------------------+
| Outer Eth/IP  | Outer UDP   | GTP-U Hdr  | Inner IP (UE Src)    | TCP / UDP Payload |
| gNB -> UPF    | DstPort 2152| TEID + QFI | 10.45.0.12 ->        | Application Data  |
| (Transport)   |             |            |   10.20.30.50        |                   |
+---------------+-------------+------------+----------------------+-------------------+
```

3. **UPF Breakout (`N6` Interface):**
   - The **UPF** acts as the **IP anchor and gateway** for the UE—even as the UE roams physically from gNodeB-1 to gNodeB-2, its IP `10.45.0.12` never changes because the SMF simply updates the `N3` GTP-U TEID pointing at the new gNodeB!
   - The UPF strips the outer `GTP-U` header, enforces session bitrates / QoS (`5QI` → DSCP mapping), optionally applies NAT, and forwards the original IP packet out its **`N6`** interface into the enterprise VRF, campus firewall, or Internet.

### MTU Overhead Trap on Cellular Links

Because `N3` GTP-U adds **IP (20B) + UDP (8B) + GTP-U (8–16B) = 36–44 bytes** (more with IPv6 transport or SRv6), the transport network between `gNodeB` and `UPF` must support **jumbo frames (≥ 1600–2000 bytes)**—or the UE PDU session MTU must be pushed lower (typically **1420–1440 bytes**) via NAS/RA to prevent silent PMTUD black holes.

## Network Slicing (`S-NSSAI`)

A **5G Network Slice** is a logically isolated end-to-end virtual network running over shared radio and transport hardware, identified by **S-NSSAI** (`SST` Slice/Service Type + optional `SD` Slice Differentiator):

| Standard `SST` | Slice Type | Target Workload |
|---|---|---|
| **`SST = 1`** | **eMBB** (Enhanced Mobile Broadband) | High-throughput video, laptops, smartphones |
| **`SST = 2`** | **URLLC** (Ultra-Reliable Low-Latency) | Factory PLC control, AGVs, remote surgery |
| **`SST = 3`** | **MIoT** (Massive IoT) | Thousands of low-bandwidth telemetry sensors |
| **`SST = 4`** | **V2X** (Vehicle-to-Everything) | Autonomous fleet coordination & telemetry |

Under the hood, slicing is enforced across all three domains:
- **Radio (RAN):** Dedicated PRB (Physical Resource Block) scheduling weights and `5QI` priority queues per slice.
- **Transport (Fronthaul / Backhaul):** Maps slice traffic onto distinct VLANs, **SRv6 / IGP Flex-Algo** paths, or **MPLS L3VPN VRFs**.
- **Core (5GC):** Dedicated SMF/UPF instances (or isolated PFCP rules + separate `N6` VRF interfaces) per slice so slice A never shares routing tables or blast radius with slice B.

## Private 5G & Local Breakout (MEC) Architecture

Why do enterprises deploy **Private 5G** (e.g., US **CBRS 3.55–3.7 GHz** Band 48, Germany 3.7–3.8 GHz, or licensed spectrum) instead of Wi-Fi alone?

- **Deterministic handoffs & range:** Smooth `Xn`/`N2` mobility across outdoor yards, ports, and warehouses at vehicle speeds with 3–5× the cell radius of 5 GHz Wi-Fi.
- **Zero interference from public devices:** Dedicated spectrum and SIM/eSIM cryptographic authentication prevent rogue laptops or noisy neighbor SSIDs from consuming airtime.
- **Local UPF Breakout (`N6` on-prem):** In public cellular, traffic backhauls hundreds of kilometers to a carrier regional UPF before touching the Internet or VPN—adding 25–60 ms RTT. By placing a lightweight **UPF on-site** (Multi-Access Edge Computing, MEC), local AGV/camera traffic exits `N6` straight into the local campus L3 core in **<10 ms**, while the control plane (`AMF`/`SMF`) can remain either on-prem or in the cloud.

> [!WARNING]
> **Routing & NAT gotcha on `N6`:** Unlike Wi-Fi where the client shares an L2 VLAN with the gateway, the UE in 5G has **no Layer 2 broadcast domain with the enterprise LAN** (ARP does not cross the UPF!). Treat the UPF `N6` edge like a routed WAN/VRF peer: advertise UE IP pools (`10.45.0.0/16`) into the campus OSPF/BGP core (or enable `proxy-arp` / SNAT on the UPF if forced onto an existing flat VLAN).

## Inspecting GTP-U and Cellular Interfaces on Linux

Capture `N3` GTP-U packets between a `gNodeB` and `UPF` (or inspect an Open5GS / free5GC lab node) with `tcpdump` / `tshark`:

```bash
# Capture N3 GTP-U user plane (UDP 2152) and N4 PFCP control plane (UDP 8805)
sudo tcpdump -i eth0 -nn 'udp port 2152 or udp port 8805'

# Decode inner UE IP flows inside GTP-U tunnels using tshark
sudo tshark -i eth0 -Y 'gtp' -T fields -e ip.src -e ip.dst -e gtp.teid -e frame.len
```

On a Linux UE / cellular router (`ModemManager` + QMI/MBIM):

```bash
# Inspect cellular signal (RSRP/RSRQ/SINR), APN/DNN, and bearer IP assignment
mmcli -m 0
ip -br addr show dev wwan0
```

## Related reading

- [Wireless LANs: Radio, Access, and Troubleshooting](06-wireless-lan-fundamentals.md)
- [Wi-Fi 6, 6E, 7 and Enterprise Roaming](07-wifi-6-7-enterprise-roaming.md)
- [IoT & Low-Power Networking: 802.15.4, 6LoWPAN, Thread, Matter, and LoRaWAN](09-iot-mesh-thread-matter-lorawan.md)
- [IGP Flexible Algorithm (RFC 9350)](../05-dynamic-routing/06c-igp-flexible-algorithm.md)
