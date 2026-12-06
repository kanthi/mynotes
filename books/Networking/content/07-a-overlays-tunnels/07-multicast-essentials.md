---
title: 'Multicast Essentials: IGMP, MLD, PIM and Snooping'
---

# Multicast Essentials: IGMP, MLD, PIM and Snooping

IP multicast delivers a single packet stream from one or more senders to an arbitrary set of receivers without the sender maintaining a per-receiver unicast session. Instead of replicating traffic at the source, routers and switches duplicate packets only at topological branch points along a distribution tree. In modern infrastructure, multicast underpins VXLAN BUM (Broadcast, Unknown-unicast, Multicast) underlay replication, precision time protocol (PTP / IEEE 1588) distribution, live market-data feeds, mDNS/SSDP service discovery, and IPv6 Neighbor Discovery (solicited-node multicast).

## Multicast Addressing and L2 Mapping

IPv4 reserves `224.0.0.0/4` (`224.0.0.0` through `239.255.255.255`) for multicast, while IPv6 reserves `ff00::/8`. Not every multicast address is routed across subnets; scope and protocol behavior depend on the prefix.

| Address Range | Protocol | Scope / Semantics |
| :--- | :--- | :--- |
| `224.0.0.0/24` | IPv4 | Link-local control (OSPF `224.0.0.5/6`, VRRP `224.0.0.18`, mDNS `224.0.0.251`). Never forwarded by routers. |
| `232.0.0.0/8` | IPv4 | Source-Specific Multicast (SSM). Receivers specify both source and group `(S, G)`. |
| `239.0.0.0/8` | IPv4 | Administratively scoped (RFC 2365), analogous to RFC 1918 private unicast. Used for VXLAN underlays and enterprise feeds. |
| `ff02::/16` | IPv6 | Link-local scope (`ff02::1` all-nodes, `ff02::2` all-routers, `ff02::1:ff00:0/104` solicited-node). |
| `ff3x::/32` | IPv6 | Source-Specific Multicast (SSM), where `x` encodes scope (`ff3e::/32` global, `ff38::/32` organization-local). |

At Layer 2, Ethernet maps IPv4 multicast into the `01:00:5e:00:00:00/25` MAC range by placing the low-order 23 bits of the 28-bit IPv4 group ID into the low 23 bits of the MAC address. Because 5 bits of the IPv4 group address are discarded, 32 distinct IPv4 multicast groups collide onto every single Ethernet multicast MAC address (for example, `224.1.1.1`, `225.1.1.1`, and `239.129.1.1` all map to `01:00:5e:01:01:01`). IPv6 maps `ff00::/8` into `33:33:xx:xx:xx:xx` using the low 32 bits of the IPv6 address, which also produces collisions across groups that share the bottom 32 bits.

> [!WARNING]
> Avoid `224.0.1.x` or `239.0.0.x` when designing enterprise or VXLAN underlay groups: `x.0.0.x` and `x.128.0.x` collide at Layer 2 with link-local `224.0.0.x` MAC addresses (`01:00:5e:00:00:xx`), causing switches with MAC-only snooping tables to flood control-plane-adjacent traffic or bypass snooping filters.

## Host Group Membership: IGMPv3 and MLDv2

Hosts do not run routing protocols; they signal interest in multicast groups to their local first-hop router (and indirectly to Layer 2 switches) using IGMP (IPv4) or MLD (IPv6, carried over ICMPv6).

- **IGMPv2 / MLDv1 (ASM-only)**: Supports `(*, G)` joins (any source sending to group `G`) and explicit Leave messages. A router sends a General Query every 125 seconds (`Query Interval`) to `224.0.0.1` (`ff02::1`), and one host per group responds after a random delay within the `Max Response Time` (default 10 seconds). Other hosts suppress their own reports to avoid storms.
- **IGMPv3 / MLDv2 (SSM-capable)**: Eliminates report suppression so switches and routers can track per-host source filters (`INCLUDE` or `EXCLUDE` source lists). Membership reports go to `224.0.0.22` (IGMPv3) or `ff02::16` (MLDv2). SSM `(S, G)` joins use `MODE_IS_INCLUDE` with a specific source `S`, bypassing shared-tree discovery entirely.

You can inspect active multicast memberships and kernel multicast routes on a Linux host with `ip maddr` and `ip mroute`:

```bash
# Show Layer 2 and Layer 3 multicast memberships per interface
ip -s maddr show dev eth0

# Force IGMPv2 on an interface if an upstream switch lacks IGMPv3 snooping
sudo sysctl -w net.ipv4.conf.eth0.force_igmp_version=2

# Verify active IGMP/MLD state in /proc
cat /proc/net/igmp
cat /proc/net/igmp6
```

## Layer 2 IGMP and MLD Snooping

By default, an Ethernet bridge treats multicast destination MACs like broadcast frames and floods them out every port in the VLAN. IGMP/MLD snooping solves this by inspecting Membership Reports and Leave messages in the data plane (or control plane CPU) to build a per-VLAN forwarding database mapping `(VLAN, Group MAC)`—or `(VLAN, S, G)` in IGMPv3-aware hardware—only to ports with interested receivers and to **mrouter** (multicast router) ports.

Two operational failure modes dominate L2 snooping deployments:

1. **Missing IGMP Querier**: Snooping switches are passive listeners. In an isolated L2 VLAN with no multicast router (such as a hypervisor storage VLAN or an L2-only VXLAN testbed), nobody sends periodic General Queries. Hosts send an unsolicited join once at boot, the switch ages out the snooping entry after `Group Membership Interval` (typically 260 seconds), and multicast traffic silently blackholes. Fix this by enabling an IGMP Snooping Querier on one switch SVI or Linux bridge.
2. **Router-port learning failure**: Switches learn mrouter ports by watching for IGMP Queries, PIM Hellos (`224.0.0.13`), or OSPF/DVMRP hellos. If a router is connected via a link where it never sends queries (for instance, a passive standby router), traffic from local sources never reaches the router.

On a Linux bridge (such as a Proxmox/KVM host or FRR container lab), snooping and querier behavior are controlled per-bridge via `ip link` and `bridge mdb`:

```bash
# Enable IGMP/MLD snooping, querier, and fast-leave on bridge br0
sudo ip link set dev br0 type bridge \
  mcast_snooping 1 \
  mcast_querier 1 \
  mcast_query_interval 6000 \
  mcast_igmp_version 3 \
  mcast_mld_version 2

# Inspect learned multicast database (MDB) entries
bridge -d -s mdb show dev br0
```

## Inter-Subnet Routing: PIM-SM and RPF

Protocol Independent Multicast – Sparse Mode (PIM-SM, RFC 7761) builds loop-free distribution trees across Layer 3 routers without requiring a specific unicast routing protocol—it queries the existing unicast RIB (OSPF, IS-IS, BGP, or static routes) for **Reverse Path Forwarding (RPF)**.

Before forwarding any multicast packet from source `S`, a router performs an RPF check: it looks up the unicast route to `S` and verifies that the packet arrived on the exact interface facing `S`. If the packet arrived on any other interface, it is dropped immediately. RPF guarantees loop freedom without needing a separate spanning-tree protocol at Layer 3.

### Shared Tree `(*, G)` vs. Shortest-Path Tree `(S, G)`

In Any-Source Multicast (ASM), receivers do not know the sender's IP in advance. PIM-SM bridges senders and receivers using a **Rendezvous Point (RP)**:

1. **Receiver registration**: The receiver's First-Hop Router (or Last-Hop Router, LHR) receives an IGMP/MLD join for `G`, looks up the RP for `G`, and sends a `(*, G)` PIM Join hop-by-hop toward the RP, forming the **RPT (Rendezvous Point Tree)**.
2. **Source registration**: When source `S` starts transmitting, its First-Hop Router (FHR) encapsulates the initial multicast packets in unicast **PIM Register** messages sent directly to the RP. The RP decapsulates them, forwards them down the `(*, G)` shared tree, and sends an `(S, G)` PIM Join back toward `S`. Once native multicast packets from `S` arrive at the RP, the RP sends a `Register-Stop` to the FHR.
3. **SPT Switchover**: As soon as the LHR receives the first packet from `S`, it knows `S`'s IP address. By default (`spt-threshold 0`), the LHR immediately sends an `(S, G)` PIM Join directly toward `S` along the unicast shortest path and sends an `(S, G, rpt)` Prune up the shared tree toward the RP, bypassing the RP for steady-state traffic.

> [!IMPORTANT]
> For production ASM deployments, use **Anycast RP** (multiple RPs sharing the same loopback `/32` advertised into the IGP, synchronized via MSDP or PIM Anycast-RP RFC 4610) or **PIM-SSM** (`232.0.0.0/8`). A single static RP is a single point of failure; Auto-RP and BSR add control-plane convergence latency and attack surface if not filtered at domain boundaries.

### Source-Specific Multicast (SSM)

PIM-SSM eliminates the RP, PIM Register encapsulation, shared trees, and SPT switchover completely. Receivers use IGMPv3/MLDv2 `INCLUDE(S)` joins, and the LHR immediately sends an `(S, G)` PIM Join straight toward `S`. SSM requires zero RP infrastructure, prevents group hijacking by unauthorized senders, and is the standard choice for modern financial feeds, video distribution, and telemetry.

## Runnable Lab: Linux Multicast Forwarding and Verification

You can test end-to-end multicast routing, RPF, and IGMPv3 joins locally on Linux using network namespaces and `smcroute` or FRR `pimd`—or verify host-level socket behavior directly with Python. The script below creates a sender and receiver bound to the loopback interface (`lo`, with `IP_MULTICAST_LOOP` enabled) using an SSM-compatible group or ASM group, demonstrating source-filter socket options (`IP_ADD_SOURCE_MEMBERSHIP`) vs. standard `IP_ADD_MEMBERSHIP`.

```python
#!/usr/bin/env python3
"""Verify ASM (IP_ADD_MEMBERSHIP) multicast send/receive on Linux loopback."""
import socket
import struct
import threading
import time

MCAST_GRP = "239.255.10.10"
MCAST_PORT = 5007
IFACE_IP = "127.0.0.1"


def receiver() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", MCAST_PORT))

    # Join group on specific interface (4-byte group + 4-byte interface IP)
    mreq = struct.pack("4s4s", socket.inet_aton(MCAST_GRP), socket.inet_aton(IFACE_IP))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    sock.settimeout(3.0)

    data, addr = sock.recvfrom(1024)
    print(f"received {data.decode()!r} from {addr}")
    sock.close()


def sender() -> None:
    time.sleep(0.2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(IFACE_IP))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    sock.sendto(b"multicast-probe-ok", (MCAST_GRP, MCAST_PORT))
    sock.close()


if __name__ == "__main__":
    t = threading.Thread(target=receiver, daemon=True)
    t.start()
    sender()
    t.join()
```

```bash
python3 mcast_probe.py
```

```text
received 'multicast-probe-ok' from ('127.0.0.1', 49152)
```

## Troubleshooting Multicast Blackholes

When multicast traffic fails to arrive across a routed or switched path, walk the tree from source to receiver in this order:

1. **Check TTL**: Applications often default to `IP_MULTICAST_TTL = 1` (notably `iperf`, `socat`, and many discovery daemons). A router decrements TTL to `0` and silently drops the packet without sending ICMP Time Exceeded for multicast destinations.
2. **Check RPF on every hop**: On FRR/Linux routers, run `vtysh -c "show ip rpf <source-ip>"` and `vtysh -c "show ip pim state"`. Asymmetric routing (where unicast traffic toward `S` leaves interface A, but multicast from `S` arrives on interface B) causes silent RPF drops. Fix with static `ip mroute` overrides or symmetric IGP metrics.
3. **Verify PIM neighbors and DR**: Confirm `PIM Hello` adjacencies (`show ip pim neighbor`) are up on all transit interfaces and that the Designated Router (DR) on multi-access LANs matches expectations.
4. **Inspect L2 Snooping MDB**: Verify the receiver port is actually present in `bridge mdb show` (or `show ip igmp snooping groups` on hardware switches) and that an active querier exists in the VLAN.
