---
title: Link Layer and Ethernet
---

# Link Layer and Ethernet

The Link Layer (Layer 2) moves frames across a single broadcast domain between directly attached interfaces. Ethernet (IEEE 802.3) is the universal wired Layer 2 standard from 1 Gbps access ports to 400G/800G datacenter spines, and Linux virtual bridges (`bridge`, Open vSwitch) implement the exact same forwarding rules in software.

## Ethernet II Frame Format

Modern IP networks use **Ethernet II** framing:

```text
┌───────────┬───────────┬───────────┬─────────────────────┬───────────┐
│  Dst MAC  │  Src MAC  │ EtherType │       Payload       │    FCS    │
│  (6 B)    │  (6 B)    │  (2 B)    │    (46–1500 B)      │   (4 B)   │
└───────────┴───────────┴───────────┴─────────────────────┴───────────┘
```

- **Preamble & SFD (8 bytes, wire-only)**: Synchronizes receiver clocks before the Destination MAC; stripped by the NIC PHY before software sees the frame.
- **Minimum Frame Size (64 bytes)**: Payload must be at least 46 bytes (padded with zeros if smaller, such as a 28-byte ARP packet). Frames shorter than 64 bytes are **runts** and dropped.
- **FCS (Frame Check Sequence, 4 bytes)**: CRC-32 checksum computed over the frame. If bit errors corrupt the frame on the wire, the receiving NIC drops it immediately and increments `rx_crc_errors`.
- **802.1Q VLAN Tag (optional, 4 bytes)**: Inserted between `Src MAC` and `EtherType` with TPID `0x8100` and a 12-bit VLAN ID (`1–4094`).

## MAC Addressing Mechanics

A MAC address is a 48-bit (6-byte) identifier written in colon-separated hex (e.g., `52:54:00:1a:2b:3c`):

- **OUI vs. NIC**: The first 3 bytes identify the vendor (Organizationally Unique Identifier); the last 3 bytes are assigned per interface.
- **I/G Bit (Bit 0 of Byte 0)**: `0` = Unicast (single interface); `1` = Multicast/Broadcast (e.g., `01:00:5e:...` for IPv4 multicast, `33:33:...` for IPv6 multicast, `ff:ff:ff:ff:ff:ff` for Layer 2 broadcast).
- **U/L Bit (Bit 1 of Byte 0)**: `0` = Universally administered (burned-in vendor MAC); `1` = Locally administered (used by VMs, `veth` pairs, containers, and OS MAC randomization).

> [!NOTE]
> MAC addresses are **flat identifiers**, not hierarchical locators. Unlike IP addresses, a MAC address carries no topological information about where a host sits in a network; switches must dynamically learn where each MAC lives.

## Switch MAC Learning and Forwarding

An Ethernet switch maintains a **MAC Address Table** (also called CAM or FDB—Forwarding Database) mapping `(MAC Address, VLAN) -> Port`.

![Ethernet switch MAC learning: source MACs learned on ingress, known destinations unicast forwarded, unknown destinations flooded](../../images/diagram-mac-learning.svg)

Every arriving frame triggers a two-step hardware/kernel pipeline:

1. **Learn Source**: Record `Src MAC -> Ingress Port` and reset the aging timer (typically `300` seconds). If a host moves from Port 1 to Port 4, its next transmitted frame updates the table entry to Port 4.
2. **Lookup Destination**:
   - **Known Unicast**: If `Dst MAC` exists in the table, forward the frame **only** out that mapped port.
   - **Unknown Unicast, Broadcast, or Multicast (BUM)**: If `Dst MAC` is `ff:ff:ff:ff:ff:ff` or absent from the table, **flood** the frame out every active port in the same VLAN **except** the ingress port.

## Full-Duplex Switching and Flow Control

Point-to-point switched links (1G through 800G) operate in **full duplex**—transmit and receive pairs run simultaneously without collisions, making legacy CSMA/CD obsolete.

When a receiver buffer fills during a traffic burst, two link-layer flow-control mechanisms exist:

- **IEEE 802.3x PAUSE**: Sends a link-wide pause frame halting all traffic on the link (rarely enabled in general-purpose IP networks because it causes head-of-line blocking).
- **IEEE 802.1Qbb Priority Flow Control (PFC)**: Pauses only specific CoS/DSCP traffic classes, used in lossless RDMA/RoCEv2 AI/storage fabrics alongside ECN.

## Inspecting Ethernet Interfaces and FDBs on Linux

```bash
# View MAC addresses, link state, and MTU
ip -br link show

# View detailed PHY speed, duplex, auto-negotiation, and link partner
sudo ethtool eth0

# Inspect NIC hardware drop and CRC error counters
sudo ethtool -S eth0 | grep -iE 'err|drop|crc|miss'

# Inspect the Linux bridge MAC learning (FDB) table
bridge fdb show br br0
```

## Failure-Mode Analysis

### MAC Flapping Across Ports

- **Symptom**: Switch logs repeatedly report `%SW_MATM-4-MACFLAP_NOTIF: Host aa:bb:cc:dd:ee:ff in vlan 10 is flapping between port Gi1/0/1 and Gi1/0/2`, accompanied by intermittent packet loss.
- **Cause**: A Layer 2 forwarding loop (STP disabled or misconfigured), an active-active server bond connected to non-LACP switch ports, or two VMs/containers accidentally assigned the same static MAC address.
- **Fix**: Verify Spanning Tree / LACP status on both ports, check `bridge fdb show` on hypervisors, and ensure locally administered MACs are unique across the broadcast domain.

### CAM / FDB Table Exhaustion

- **Symptom**: Traffic between known hosts suddenly floods across all switch ports, saturating unrelated links.
- **Cause**: A host or misbehaving container floods frames with randomized source MACs, filling the hardware CAM table; new legitimate MACs cannot be learned and fall back to unknown-unicast flooding.
- **Fix**: Enable port-security / MAC-limit thresholds on access ports and audit for spoofed-MAC traffic generators.

### Duplex Mismatch and `rx_crc_errors`

- **Symptom**: A link shows `UP`, but throughput collapses to kilobits per second and `ethtool -S` shows climbing `rx_crc_errors`, `late_collisions`, or `frame_errors`.
- **Cause**: One end is hardcoded to `100/full` while the other auto-negotiates to `100/half`, or a damaged fiber patch/SFP+ optic is introducing bit errors.
- **Fix**: Leave auto-negotiation enabled on both ends of twisted-pair links, inspect fiber light levels (`ethtool -m eth0`), and swap suspect patch cables or transceivers (see [Physical Ethernet Diagnostics](04b-physical-ethernet-diagnostics.md)).

### Broadcast / BUM Storm

- **Symptom**: Link utilization hits 100% across an entire VLAN, CPU spikes on every attached host, and ARP/STP control planes starve.
- **Cause**: Two switch ports bridged together without Spanning Tree Protocol (STP), causing broadcast/unknown-unicast frames to circulate endlessly.
- **Fix**: Enable RSTP/MSTP with BPDU Guard on access ports, and apply storm-control rate limits on BUM traffic.

## Related Chapters

- [Physical Ethernet Diagnostics](04b-physical-ethernet-diagnostics.md)
- [Packets, Frames, Encapsulation](03-packets-frames-encapsulation.md)
- [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md)
- [Ethernet and MAC](../03-layer-2/01-ethernet-mac.md)
