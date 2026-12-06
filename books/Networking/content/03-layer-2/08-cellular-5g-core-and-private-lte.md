---
title: '08. 4G/5G Packet Core, GTP-U, Network Slicing, and Private 5G'
---

# 4G/5G Packet Core, GTP-U, Network Slicing, and Private 5G

Cellular packet cores decouple radio mobility from IP routing by encapsulating every device's IP packets inside **GTP-U (GPRS Tunneling Protocol - User Plane)** tunnels between the base station and a central or edge **User Plane Function (UPF)**. In 5G Standalone (5G SA), the control plane transitions from legacy point-to-point Diameter and GTP-C interfaces to a cloud-native **Service-Based Architecture (SBA)** over HTTP/2 and JSON.

![5G Standalone control plane and GTP-U user-plane path](../../images/diagram-5g-packet-core-upf.svg)

## 4G EPC vs. 5G Standalone (SBA and CUPS)

In 4G Evolved Packet Core (EPC), the **MME** handles mobility over S1-MME (SCTP), while the **SGW** and **PGW** forward user traffic over GTP-U and exchange control state over GTP-C. 5G SA introduces two structural changes:

1. **Service-Based Architecture (SBA):** Control-plane Network Functions (**NFs**) expose RESTful APIs over **HTTP/2 + TLS + JSON** (OpenAPI 3.0) and discover each other dynamically via the **NRF (Network Repository Function)**:
   - **AMF (Access and Mobility Management Function):** Terminates UE NAS signaling (`N1`) and gNodeB NGAP over SCTP (`N2`).
   - **SMF (Session Management Function):** Allocates UE IP addresses, selects UPFs, and enforces QoS policies.
   - **UDM / AUSF:** Unified Data Management and Authentication Server Function (`5G-AKA` / `EAP-AKA'` using SUPI/SUCI encrypted subscriber identifiers).
   - **PCF / NSSF:** Policy Control Function and Network Slice Selection Function.
2. **Control and User Plane Separation (CUPS):** The **SMF** (control) programs the **UPF** (data) over the **N4** interface using **PFCP (Packet Forwarding Control Protocol, UDP `8805`)**. This allows a centralized SMF to control lightweight UPFs deployed at factory floors, cell sites, or regional edge data centers.

## User Plane Forwarding and GTP-U Encapsulation

Every Packet Data Unit (PDU) session establishes a bidirectional GTP-U tunnel (`UDP port 2152`) across the **N3** interface (gNB to UPF) and optionally **N9** (intermediate UPF to anchor UPF) before decapsulating to standard IP on **N6** (Data Network):

```text
[Outer IP] + [Outer UDP: 2152] + [GTP-U Header (TEID + QFI Ext)] + [Inner UE IP Packet]
```

- **TEID (Tunnel Endpoint Identifier):** A 32-bit value assigned independently for Uplink (at the UPF) and Downlink (at the gNB) via NGAP and PFCP.
- **Overhead and MTU:** An IPv4 GTP-U tunnel adds `20 (IP) + 8 (UDP) + 8 (GTP-U) + 4–8 (Ext Header) = 40–44 bytes` of overhead (or `60–64 bytes` over IPv6 transport). Consequently, operators either enforce `1600+` byte MTU on the N3/N9 transport network or push a `1400–1420` byte MTU to the UE during PDU Session Establishment.

> [!IMPORTANT]
> Never allow silent fragmentation of outer GTP-U packets on the N3/N9 transport path. Fragmenting `UDP 2152` degrades UPF forwarding throughput by an order of magnitude and breaks hardware RSS/ECMP hashing across NIC queues.

## 5G QoS Flow Model

Unlike 4G EPC's coarse EPS Bearers, 5G schedules traffic at the **QoS Flow** level. Each flow is tagged with a **QFI (QoS Flow Identifier, 6-bit)** inside the GTP-U Extension Header (`PDU Session Container`, type `0x85`) and mapped to a **5QI (5G QoS Identifier)** profile:

| 5QI | Resource Type | Priority | Packet Delay Budget | Typical Workload |
| :--- | :--- | :--- | :--- | :--- |
| `1` | GBR (Guaranteed Bit Rate) | `20` | `100 ms` | Conversational Voice (VoNR) |
| `5` | Non-GBR | `10` | `100 ms` | IMS Signaling |
| `9` | Non-GBR | `90` | `300 ms` | Default best-effort internet |
| `82` / `83` | Delay-Critical GBR | `19` / `22` | `10 ms` | Discrete automation / robotics |

## Network Slicing

A **Network Slice** is an end-to-end logical network isolated across RAN scheduling, transport, and core NFs, identified by **S-NSSAI** (Single Network Slice Selection Assistance Information):

- **SST (Slice/Service Type, 8 bits):** Standardized values: `1` = eMBB (Enhanced Mobile Broadband), `2` = URLLC (Ultra-Reliable Low-Latency), `3` = MIoT (Massive IoT), `4` = V2X.
- **SD (Slice Differentiator, 24 bits):** Optional tenant/application hex identifier (e.g., `SST=1, SD=0x010203` for a specific enterprise campus).

Traffic isolation is enforced by mapping each S-NSSAI to dedicated UPFs, separate VRF/MPLS/SRv6 transport instances on N3/N6, and distinct RAN PRB (Physical Resource Block) quotas.

## Private 5G and Local Breakout

Enterprises deploy Private 5G/LTE in warehouses, ports, mines, and hospitals where Wi-Fi handoffs or interference are unacceptable:

- **Spectrum:** In the US, **CBRS (Band 48 / n48, `3550–3700 MHz`)** provides `150 MHz` of shared spectrum managed by a cloud **SAS (Spectrum Access System)**. Globally, dedicated industrial mid-band allocations exist in **n77/n78 (`3.3–4.2 GHz`)** and **n79 (`4.4–5.0 GHz`)**.
- **Local Breakout (LBO):** Placing an on-premises UPF directly inside the facility keeps N6 traffic local (e.g., AGV telemetry, machine-vision cameras) with `< 10 ms` round-trip latency and zero dependency on backhaul to a carrier core.

## Lab Verification: Open5GS and UERANSIM

You can run a complete 5G SA core (**Open5GS**) and simulated gNB/UE (**UERANSIM**) on Linux to inspect NGAP, PFCP, and GTP-U tunnels directly:

```bash
# On the UERANSIM UE host, start the gNB and UE simulators
sudo nr-gnb -c config/open5gs-gnb.yaml &
sudo nr-ue -c config/open5gs-ue.yaml &

# Verify the UE received a PDU session tunnel interface (uesimtun0)
ip addr show uesimtun0

# Route traffic through the 5G GTP-U user plane
ping -I uesimtun0 -c 4 1.1.1.1

# On the UPF host, capture N2 (NGAP/SCTP), N4 (PFCP), and N3 (GTP-U) traffic
sudo tshark -i any -f "sctp or udp port 8805 or udp port 2152" \
  -Y "ngap || pfcp || gtp" -V
```

## Production Failure Modes

- **GTP-U TEID / PFCP Stale State:** If a UPF restarts without synchronizing PFCP association state with the SMF, the gNB continues sending uplink GTP-U packets with old TEIDs, which the UPF drops silently (`TEID not found`). Verify PFCP Heartbeat (`UDP 8805`) and Session Establishment/Modification counts in UPF metrics.
- **N3/N6 MTU Blackholing:** TCP connections stall after the TLS handshake when the UE sends `1500`-byte packets without MSS clamping at the UPF N6 interface (`iptables -t mangle -A POSTROUTING -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --set-mss 1360`).
- **SCTP Multihoming Asymmetry on N2:** gNodeBs often bind dual SCTP endpoints for redundancy. Stateful firewalls between the RAN and AMF that drop SCTP `INIT-ACK` or secondary path `HEARTBEAT` chunks cause silent N2 setup failures.
- **USIM Authentication Mismatch:** `5G-AKA` fails with `MAC failure` or `Sync failure` if the `K` (128-bit key), `OPc` (operator variant), and `IMSI/SUPI` programmed into the physical eSIM/USIM do not match the UDM/AuC database byte-for-byte.
