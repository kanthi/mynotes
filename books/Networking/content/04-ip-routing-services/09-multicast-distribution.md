---
title: Multicast Membership and Distribution Trees
---

# Multicast Membership and Distribution Trees

IP multicast delivers a single packet stream from a sender to an arbitrary set of interested receivers without the sender tracking receiver addresses or duplicating packets at the source. Routers replicate packets only at branch points in a loop-free distribution tree, using host membership protocols at the edge and Reverse Path Forwarding (RPF) across the routed core.

## Multicast Addressing and Layer 2 Mapping

Multicast addresses identify a *group* rather than an interface:

| Family | Range | Scope / Usage |
| :--- | :--- | :--- |
| IPv4 | `224.0.0.0/24` | Link-local control (OSPF `224.0.0.5/6`, VRRP `224.0.0.18`, mDNS `224.0.0.251`) |
| IPv4 | `232.0.0.0/8` | Source-Specific Multicast (SSM, RFC 4607) |
| IPv4 | `239.0.0.0/8` | Administratively scoped (organization-local) |
| IPv6 | `ff02::/16` | Link-local scope (All-Nodes `ff02::1`, All-Routers `ff02::2`, NDP) |
| IPv6 | `ff3x::/32` | Source-Specific Multicast (SSM) |

At Layer 2, Ethernet maps IPv4 multicast addresses to `01:00:5e:00:00:00`–`01:00:5e:7f:ff:ff` by copying the **low 23 bits** of the 28-bit IPv4 multicast group ID into the MAC address. Because 5 bits of the IPv4 group address are discarded, 32 distinct IPv4 multicast groups alias to the exact same Ethernet MAC (for example, `224.1.1.1` and `239.129.1.1` both map to `01:00:5e:01:01:01`). IPv6 maps the low 32 bits of the group into `33:33:xx:xx:xx:xx`.

## Edge Membership: IGMP, MLD, and L2 Snooping

Hosts signal group interest to their first-hop router using **IGMPv2/v3** (IPv4) or **MLDv1/v2** (IPv6):

- **IGMPv2 / MLDv1 (`(*, G)`):** Receivers join a group `G` from *any* source.
- **IGMPv3 / MLDv2 (`(S, G)`):** Receivers specify both the source `S` and group `G` (INCLUDE mode), enabling Source-Specific Multicast without a Rendezvous Point.

On Layer 2 switches, **IGMP/MLD snooping** inspects membership reports so multicast frames are forwarded only out switch ports with active receivers instead of flooding every port in the VLAN.

> [!WARNING]
> IGMP snooping requires an active **IGMP Querier** on the VLAN (either an L3 multicast router or a switch configured as a querier). Without periodic IGMP General Queries, hosts stop refreshing their membership reports, snooping entries age out (typically after 260 seconds), and multicast streams drop silently across the L2 segment.

## Distribution Trees: PIM-SM and SPT Switchover

Protocol Independent Multicast – Sparse Mode (**PIM-SM**, RFC 7761) builds loop-free forwarding trees using the existing unicast routing table without requiring a specific IGP.

![PIM-SM shared tree (*, G) rooted at the Rendezvous Point switching over to the Shortest-Path Tree (S, G) directly toward the source, with Reverse Path Forwarding (RPF) checking incoming_iface == fib_rpf_iface(S) on every hop](../../images/diagram-multicast-pim-rpf.svg)

1. **Shared Tree `(*, G)`:** Receivers send IGMP Joins to their Last-Hop Router (LHR), which sends a PIM `(*, G)` Join toward the **Rendezvous Point (RP)**. Concurrently, the sender's First-Hop Router (FHR) encapsulates initial packets in PIM Register messages to the RP.
2. **SPT Switchover `(S, G)`:** Once the LHR receives packets from source `S`, it learns `S`'s unicast IP and sends a PIM `(S, G)` Join directly toward `S` along the shortest unicast path, bypassing the RP. It then prunes `S` from the shared tree.
3. **PIM-SSM (`232.0.0.0/8`):** When receivers use IGMPv3/MLDv2 to specify `(S, G)` directly, the network skips the RP and `(*, G)` shared tree entirely, building the `(S, G)` Shortest-Path Tree from hop one. Modern financial, broadcast, and telemetry networks strongly prefer PIM-SSM for its operational simplicity.

## Reverse Path Forwarding (RPF)

Because multicast packets are addressed to a group `G` rather than a unicast destination, routers cannot look up `G` in the unicast FIB to prevent loops. Instead, every multicast router enforces **Reverse Path Forwarding (RPF)** on every incoming multicast packet:

```text
if incoming_iface == fib_rpf_iface(S):
    forward to outgoing interface list (OIL)
else:
    drop (fail RPF)
```

The router looks up the **source IP `S`** (or RP address for `(*, G)`) in the unicast RIB (or Multicast RIB). If the packet arrived on the exact interface the router would use to reach `S`, it passes RPF and is replicated to all interfaces in the `(S, G)` Outgoing Interface List (OIL). Otherwise, it is dropped immediately.

## Inspecting Multicast State on Linux

On Linux hosts and routers (e.g., running FRRouting `pimd`), verify group memberships, kernel multicast routing cache (MFC), and packet delivery:

```bash
# View L2/L3 multicast group memberships per interface
ip maddr show dev eth0

# View active kernel (S, G) multicast forwarding routes (MFC)
ip mroute show

# Capture IGMP and PIM control traffic
sudo tcpdump -ni eth0 'igmp or proto pim'
```

To allow a Linux host to accept multicast traffic on a multi-homed interface or test joins, verify `net.ipv4.conf.all.mc_forwarding` (on routers) and check `net.ipv4.igmp_max_memberships` (default `20`, which can be exhausted by container workloads subscribing to many groups).

## Production Failure Modes

- **RPF Failure on Asymmetric Links:** If unicast traffic from `S` arrives on `eth0`, but the router's unicast FIB prefers `eth1` to reach `S` (due to asymmetric BGP/OSPF metrics or a static route), every multicast packet arriving on `eth0` fails the RPF check and is silently dropped.
- **Missing IGMP Querier in Switched VLANs:** A pure L2 VLAN without a multicast router or configured L2 IGMP querier works initially when hosts send unsolicited IGMP Joins, then drops all multicast traffic ~4 minutes later when snooping timers expire.
- **TTL=1 Default on Senders:** Many multicast applications (including `ping` or default UDP sockets) set `IP_MULTICAST_TTL=1`, which restricts packets to the local subnet and causes the FHR to drop them without forwarding across routed hops.
- **23-Bit IPv4 MAC Aliasing:** Placing two high-throughput feeds on groups that differ only in their upper 5 bits (e.g., `239.1.1.1` and `239.129.1.1`) causes NIC hardware MAC filters and L2 switches to deliver both feeds to hosts subscribed to only one.
