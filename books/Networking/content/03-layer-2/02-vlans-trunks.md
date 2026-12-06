---
title: VLANs & Trunks
---

# VLANs & Trunks

A Virtual LAN (VLAN, IEEE 802.1Q) partitions a single physical Layer 2 switch fabric into multiple isolated broadcast domains. Hosts in VLAN 10 never receive broadcasts, ARP requests, or unknown-unicast floods from VLAN 20, even when both share the same switch backplane and inter-switch cables.

![Access ports untagged traffic versus an 802.1Q tagged trunk link](../../images/diagram-vlan-trunk.svg)

## The IEEE 802.1Q Tag Format

802.1Q inserts a 4-byte tag between the Source MAC and the original EtherType:

```text
+----------+----------+---------------+---------------+-------------------+---------+
| Dst MAC  | Src MAC  | TPID (0x8100) | TCI (2 Bytes) | Orig EtherType    | Payload |
|  (6 B)   |  (6 B)   |    (2 B)      | PCP|DEI| VID  |     (2 B)         |  + FCS  |
+----------+----------+---------------+---------------+-------------------+---------+
```

- **TPID (`16 bits`)**: `0x8100` identifies an 802.1Q tagged frame.
- **PCP (`3 bits`)**: Priority Code Point (802.1p CoS, values `0–7`) for Layer 2 QoS queuing.
- **DEI (`1 bit`)**: Drop Eligible Indicator.
- **VID (`12 bits`)**: VLAN Identifier (`1–4094` usable; `0` means priority-only frame with no VLAN, `4095` is reserved).

> [!NOTE]
> Adding 4 bytes pushes a standard 1500-byte IP payload frame from 1518 bytes to **1522 bytes**. All modern Ethernet NICs and switches support 1522+ byte frames transparently, though legacy drivers or strict `mtu 1500` tunnel interfaces can still drop 802.1Q-tagged frames if baby-giant frames are disabled.

## Access Ports vs. Trunk Ports

| Port Mode | Ingress Behavior | Egress Behavior | Typical Connection |
| :--- | :--- | :--- | :--- |
| **Access** | Accepts untagged frames (drops tagged frames unless voice VLAN); assigns port's PVID | Strips the 802.1Q tag; sends untagged frames | Workstations, printers, single-tenant bare-metal NICs |
| **Trunk** | Accepts tagged frames for allowed VLANs; assigns **Native VLAN** (PVID) to any untagged frame | Preserves 802.1Q tag for allowed VLANs; sends Native VLAN untagged (unless `tag-native` is set) | Switch-to-switch uplinks, hypervisors, router-on-a-stick, Kubernetes nodes |

### Native VLAN Security Best Practice

In production networks:
1. Never leave the Native VLAN on a trunk as default `VLAN 1`.
2. Set the Native VLAN to an unused "blackhole" VLAN (e.g., `VLAN 999`)—or configure **tag all VLANs on trunks** (`vlan dot1q tag native` / `untagged-vlan none`)—so untagged frames cannot cross between access and trunk domains.
3. Explicitly prune `allowed vlan` lists on trunks rather than permitting `1-4094`, limiting blast radius for broadcast storms and spanning-tree topology changes.

## Inter-VLAN Routing

Because VLANs are separate Layer 2 broadcast domains (and normally map 1:1 to IP subnets), traffic between VLAN 10 (`10.10.10.0/24`) and VLAN 20 (`10.10.20.0/24`) must pass through a Layer 3 router:

- **SVI / IRB (Switched Virtual Interface)**: On an L3 switch, virtual interfaces (`Vlan10`, `Vlan20`) sit directly on the routing ASIC and forward inter-VLAN packets at line rate.
- **Router-on-a-Stick**: A trunk link connects a switch to a router sub-interface (`eth0.10`, `eth0.20`). Traffic hairpins up and back down the same physical trunk, sharing its bandwidth.

## Hands-On Lab: Linux VLAN-Aware Bridge

Modern Linux uses a single **VLAN-aware bridge** (`vlan_filtering 1`) rather than creating separate bridges per VLAN:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Create a VLAN-aware bridge
ip link add br-vlans type bridge vlan_filtering 1
ip link set br-vlans up

# Create two access namespaces on VLAN 10 and VLAN 20
ip netns add ns-v10
ip netns add ns-v20
ip link add veth-10 type veth peer name eth0 netns ns-v10
ip link add veth-20 type veth peer name eth0 netns ns-v20

ip link set veth-10 master br-vlans && ip link set veth-10 up
ip link set veth-20 master br-vlans && ip link set veth-20 up

# Assign PVID + untagged egress (access port behavior), removing default VLAN 1
bridge vlan del dev veth-10 vid 1
bridge vlan add dev veth-10 vid 10 pvid untagged

bridge vlan del dev veth-20 vid 1
bridge vlan add dev veth-20 vid 20 pvid untagged

# Create SVI interfaces on the bridge itself for inter-VLAN routing
bridge vlan add dev br-vlans vid 10 self
bridge vlan add dev br-vlans vid 20 self
ip link add link br-vlans name br-vlans.10 type vlan id 10
ip link add link br-vlans name br-vlans.20 type vlan id 20
ip addr add 10.10.10.1/24 dev br-vlans.10 && ip link set br-vlans.10 up
ip addr add 10.10.20.1/24 dev br-vlans.20 && ip link set br-vlans.20 up

# Configure host namespaces
ip -n ns-v10 addr add 10.10.10.10/24 dev eth0 && ip -n ns-v10 link set eth0 up
ip -n ns-v10 route add default via 10.10.10.1
ip -n ns-v20 addr add 10.10.20.20/24 dev eth0 && ip -n ns-v20 link set eth0 up
ip -n ns-v20 route add default via 10.10.20.1

sysctl -w net.ipv4.ip_forward=1 >/dev/null

# Verify VLAN isolation at L2 and routed reachability at L3
bridge vlan show
ip netns exec ns-v10 ping -c 2 -W 1 10.10.20.20

# Cleanup
ip link del br-vlans
ip netns del ns-v10
ip netns del ns-v20
```

## Production Failure Modes

### 1. Native VLAN Mismatch

If Switch A's trunk has `native vlan 10` and Switch B's trunk has `native vlan 20`, untagged frames sent by Switch A from VLAN 10 arrive untagged at Switch B and are placed into VLAN 20—silently leaking traffic across security boundaries and triggering STP/CDP mismatch alerts.

### 2. Double-Tagging VLAN Hopping

If an attacker sits on an access port assigned to the same VLAN as a trunk's Native VLAN (commonly `VLAN 1`), they can craft a frame with two 802.1Q tags (`outer=Native_VLAN, inner=Target_VLAN`). The first switch strips the outer Native VLAN tag and forwards the frame untagged-for-outer onto the trunk; the downstream switch reads the inner tag and delivers the frame into `Target_VLAN`. Tagging the native VLAN on trunks or using an unused native VLAN eliminates this attack.

### 3. Missing VLAN on an Intermediate Trunk

L2 connectivity fails silently when a new VLAN is added at edge switches A and C, but omitted from `switchport trunk allowed vlan` on core switch B in between. Always validate end-to-end VLAN membership across every trunk hop (`show interfaces trunk` or `bridge vlan show`).
