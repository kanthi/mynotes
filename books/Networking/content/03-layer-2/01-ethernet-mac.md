---
title: Ethernet & MAC Learning
---

# Ethernet & MAC Learning

Ethernet switches forward frames at wire speed without IP routing tables by maintaining a Forwarding Database (FDB)—also called a Content Addressable Memory (CAM) table—that maps 48-bit MAC addresses to switch ports and VLANs. Every switch learns dynamically from incoming source MACs and makes forwarding decisions from destination MACs.

![Distribution switch multi-homed topology with redundant uplinks](../../images/diagram-dist-switch-multihome.svg)

## Ethernet Frame Format and MAC Addressing

An IEEE 802.3 Ethernet frame carries a 14-byte header (18 bytes with an 802.1Q VLAN tag) and a 4-byte trailing Frame Check Sequence (FCS):

```text
+---------------+---------------+------------+-----------+-------------------+---------+
| Dst MAC (6 B) | Src MAC (6 B) | 802.1Q (4) | Type (2B) | Payload (46-1500) | FCS (4) |
+---------------+---------------+------------+-----------+-------------------+---------+
```

- **EtherType (`2 B`)**: Identifies the encapsulated Layer 3 protocol (`0x0800` for IPv4, `0x0806` for ARP, `0x86DD` for IPv6, `0x8100` for 802.1Q VLAN tag).
- **FCS (`4 B`)**: CRC-32 checksum computed over the frame. Switches and NICs silently drop frames with bad FCS (counted as `rx_crc_errors`).

### Anatomy of a 48-Bit MAC Address

A MAC address (e.g., `02:42:ac:11:00:02`) is split into a 24-bit Organizationally Unique Identifier (OUI) and a 24-bit NIC-specific suffix. Two bits in the first octet carry architectural meaning:

| Bit (First Octet) | `0` | `1` |
| :--- | :--- | :--- |
| **Bit 0 (I/G — Individual/Group)** | Unicast frame | Multicast (`01:00:5e:...` IPv4, `33:33:...` IPv6) or Broadcast (`ff:ff:ff:ff:ff:ff`) |
| **Bit 1 (U/L — Universal/Local)** | Globally burned-in OUI address | Locally administered (containers, VMs, Wi-Fi/OS privacy randomization) |

> [!NOTE]
> Modern client operating systems (Linux NetworkManager, macOS, iOS, Android, Windows 11) randomize the locally administered MAC per SSID on Wi-Fi networks by default. Enterprise NAC and DHCP reservation policies must account for randomized MACs or disable per-SSID randomization via MDM on managed corporate SSIDs.

## The MAC Learning Pipeline

A switch executes the same four-step pipeline on every incoming frame:

![MAC learning pipeline: learn source MAC, then forward or flood destination MAC](../../images/diagram-mac-learning.svg)

1. **Ingress Parse & FCS Check**: Validate frame length (>= 64 bytes) and CRC-32. Drop corrupted frames.
2. **Source Learning**: Read `(src_mac, vlan_id)` and record `(src_mac, vlan_id) -> ingress_port` in the FDB, resetting its aging timer (typically **300 seconds**). If `src_mac` was previously seen on a different port in the same VLAN, update the port mapping immediately (a **MAC move**).
3. **Destination Lookup**:
   - **Broadcast (`ff:ff:ff:ff:ff:ff`) or Unknown Unicast**: Flood out every port in the same VLAN *except* the ingress port.
   - **Known Unicast**: Forward out the single learned egress port. If the learned egress port equals the ingress port, **filter** (drop) the frame.
   - **Multicast**: Flood within the VLAN unless IGMP/MLD snooping constrains forwarding to interested ports.
4. **Aging**: Entries with no matching source traffic for 300 seconds are evicted to reclaim FDB space and adapt to unplugged or moved hosts.

## Multi-Homed Hosts and Active-Active Uplinks

When a server or access switch connects to two distribution switches simultaneously (`sw-dist-1` and `sw-dist-2`), Layer 2 learning creates two constraints:

- **No Duplicate MACs on Active Paths**: If a host transmits from the same MAC over two independent non-bonded links, upstream switches see the MAC bounce between ports on every packet.
- **Bonding / MLAG Required for Active-Active**: Use IEEE 802.3ad LACP (`mode=802.3ad`) into an MLAG/EVPN-ESI pair so both switches treat the two physical links as a single logical port, or use `active-backup` bonding so only one link transmits at a time.

## Hands-On Lab: Observing Linux Bridge FDB Learning

You can observe MAC learning, aging, and forwarding table updates directly using a Linux bridge and two network namespaces:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Create a bridge and two namespaces
ip link add br-l2 type bridge
ip link set br-l2 up

for n in h1 h2; do
    ip netns add "$n"
    ip link add "veth-$n" type veth peer name "eth0" netns "$n"
    ip link set "veth-$n" master br-l2
    ip link set "veth-$n" up
    ip -n "$n" link set eth0 up
done

ip -n h1 addr add 10.50.0.1/24 dev eth0
ip -n h2 addr add 10.50.0.2/24 dev eth0

# Trigger ARP + ICMP so br-l2 learns both MACs
ip netns exec h1 ping -c 2 -W 1 10.50.0.2 >/dev/null

# Inspect learned dynamic FDB entries
bridge fdb show br br-l2 | grep -v 'permanent'

# Cleanup
ip link del br-l2
ip netns del h1
ip netns del h2
```

## Production Failure Modes

### 1. MAC Flapping (L2 Loop or Uncoordinated Dual-Homing)

If the same MAC rapidly alternates between two ports (`%MAC_MOVE` / `br0: received packet on eth1 with own address as source`), either an unmanaged L2 loop is reflecting frames or a VM/container migrated without updating/tearing down the old vNIC. Check `bridge monitor fdb` on Linux or `show mac address-table` / `show logging` on switches.

### 2. Asymmetric ARP vs. FDB Aging Timers (Unicast Flooding)

Switches default to a **300-second** MAC aging timer, while many routers default to a **20-minute to 4-hour** ARP cache timeout. If a quiet server receives only unidirectional traffic from a router for >5 minutes, the switch ages out the server's MAC while the router still has its ARP entry—turning all subsequent return traffic to that server into **unknown unicast flooding** across the entire VLAN.

- **Remediation**: Align switch FDB aging >= router ARP timeout, or enable active ARP refresh / gratuitous ARP on quiet hosts.

### 3. CAM / FDB Table Exhaustion

Hardware switches hold a fixed FDB capacity (e.g., 32k–128k entries on modern ToR ASICs). A compromised host sending frames with randomized source MACs fills the FDB, forcing legitimate traffic to flood out all ports (turning the switch into a hub).

- **Remediation**: Enable **Port Security / MAC limiting** (`max-macs` per access port) and **DHCP Snooping + Dynamic ARP Inspection (DAI)** on untrusted access ports.
