---
title: IPv4 Addressing and Subnetting
---

# IPv4 Addressing and Subnetting

An IPv4 address is a 32-bit unsigned integer written in dotted-decimal notation (`a.b.c.d`, four 8-bit octets). Every IPv4 interface requires both an address and a **prefix length** (CIDR notation, `/0` through `/32`) so the host can determine which destinations are local on the Layer 2 segment and which require forwarding to a next-hop router.

## Prefix Length, Netmask, and Bit Boundaries

A CIDR prefix `/p` means the most significant `p` bits identify the **network** and the remaining `32 - p` bits identify the **host** within that network.

For example, `192.0.2.77/26`:
- Prefix length: `/26` (`255.255.255.192` in dotted-decimal netmask, `0.0.0.63` wildcard mask).
- Block size in the 4th octet: $2^{32-26} = 64$ addresses (`0..63`, `64..127`, `128..191`, `192..255`).
- Network address (host bits all `0`): `192.0.2.64`.
- Broadcast address (host bits all `1`): `192.0.2.127`.
- Usable host range: `192.0.2.65` – `192.0.2.126` ($64 - 2 = 62$ addresses).

Two special prefix lengths deviate from the $2^{32-p} - 2$ formula:
- **`/31` (RFC 3021)**: Used on point-to-point router links. Both addresses are usable hosts with no network or broadcast address wasted.
- **`/32`**: Represents a single host route or loopback interface (e.g., `10.255.0.1/32` for BGP router-IDs and anycast VIPs).

```python
import ipaddress

net = ipaddress.IPv4Interface("192.0.2.77/26").network
print(f"Network:   {net.network_address}")
print(f"Netmask:   {net.netmask}")
print(f"Broadcast: {net.broadcast_address}")
print(f"Usable:    {net.num_addresses - 2} ({next(net.hosts())} - {list(net.hosts())[-1]})")
```

## Reserved and Special-Use IPv4 Ranges

IANA reserves several blocks that must not be routed on the public Internet or must be handled with specific semantics:

| CIDR Block | RFC | Purpose & Operational Notes |
|---|---|---|
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | RFC 1918 | Private enterprise/campus addressing; requires NAT/proxy for Internet egress |
| `100.64.0.0/10` | RFC 6598 | Shared Address Space (CGNAT, carrier/overlay/Tailscale); avoids RFC 1918 collisions |
| `127.0.0.0/8` | RFC 1122 | Host loopback; packets never leave the host network stack |
| `169.254.0.0/16` | RFC 3927 | Link-local (APIPA, cloud metadata `169.254.169.254`, BGP unnumbered/link-local peers) |
| `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24` | RFC 5737 | TEST-NET-1/2/3 for documentation and lab examples |
| `224.0.0.0/4` | RFC 5771 | IPv4 multicast (`224.0.0.0/24` is link-local control traffic such as OSPF/VRRP) |
| `0.0.0.0/8` | RFC 1122 | "This host on this network" (`0.0.0.0/0` is the default route) |

> [!NOTE]
> `100.64.0.0/10` is widely used in 2025–2026 cloud-native and overlay networks (such as Kubernetes pod/service overlays, CGNAT, and mesh VPNs) specifically because it does not overlap with RFC 1918 corporate LANs.

## Longest Prefix Match (LPM) and Host Routing

When the kernel forwards or originates an IPv4 packet, it looks up the destination IP in the Forwarding Information Base (FIB) using **Longest Prefix Match (LPM)**: the route with the largest prefix length (`/p`) that matches the destination wins, regardless of route insertion order.

```bash
# Inspect the kernel IPv4 routing table and resolve the exact path for a destination
ip -4 route show
ip -4 route get 10.20.4.55
```

```text
default via 10.20.0.1 dev eth0 proto static
10.20.0.0/22 dev eth0 proto kernel scope link src 10.20.0.15
10.20.4.0/24 via 10.20.0.254 dev eth0 proto static
```

For `10.20.4.55`:
1. `0.0.0.0/0` matches (0 bits).
2. `10.20.0.0/22` does **not** match (`10.20.0.0`–`10.20.3.255`).
3. `10.20.4.0/24` matches (24 bits) and wins, sending traffic via `10.20.0.254`.

If a route for `10.20.4.55/32` is added, `/32` beats `/24`.

## Multi-Homing and Subnet Boundaries

A Layer 3 boundary (router or distribution switch SVI) separates IPv4 subnets. When a host or server connects to multiple networks—such as a production VLAN and a storage or out-of-band management VLAN—each interface must sit in a **distinct, non-overlapping subnet**.

![Distribution switch multi-homed host across distinct subnets](../../images/diagram-dist-switch-multihome.svg)

Placing two NICs on the same host into the *same* IPv4 subnet (or overlapping subnets) triggers classic multi-homing failures on Linux:
- **ARP flux**: Because Linux uses the weak host model by default (`arp_ignore=0`, `arp_announce=0`), the kernel may answer an ARP request for `eth0`'s IP out of `eth1`, binding both IPs to one MAC or flipping traffic unpredictably.
- **Asymmetric return paths**: Traffic enters via `eth1` and leaves via `eth0` (whichever matches the default route), breaking stateful firewalls and `rp_filter` (Reverse Path Filtering).

```bash
# Inspect Linux reverse-path filtering and ARP behavior on multi-homed hosts
sysctl net.ipv4.conf.all.rp_filter net.ipv4.conf.all.arp_ignore net.ipv4.conf.all.arp_announce
```

> [!WARNING]
> Setting `net.ipv4.conf.all.rp_filter=1` (strict mode) on a multi-homed host with asymmetric routing silently drops valid ingress packets. Use `rp_filter=2` (loose mode) or policy routing (`ip rule`) when multiple uplinks carry overlapping destination prefixes.

## Common IPv4 Subnetting Failure Modes

| Failure Mode | Mechanism | Symptom |
|---|---|---|
| **Netmask mismatch on same LAN** | Host A has `/24`, Host B has `/25` on the same VLAN | Host A treats `.130` as on-link (ARPs for it); Host B sends `.10` to default gateway; partial or one-way failure |
| **Overlapping CIDRs across VPN/VPC** | Local LAN and remote site both use `10.0.0.0/16` | LPM prefers connected `/16` or `/24` over tunnel route; remote hosts become unreachable |
| **Using network or broadcast IP on host** | Assigning `.0` or `.255` in a `/24` to a server | Some stacks accept it, others drop it or flood broadcast; breaks connectivity selectively |
| **Missing default gateway or wrong next-hop** | Gateway IP is outside the interface's configured subnet | `RTNETLINK answers: Network is unreachable` when adding default route |

## Design subnets around routing and failure boundaries

Subnet design starts with the routes and systems that must communicate, then assigns CIDRs with room for growth. Keep public and private reachability explicit in route tables and firewall policy; a subnet's name does not make it private. For cloud networks, reserve space for provider-managed addresses, VPN or peering links, and future service ranges before carving small application segments. Document both the address plan and the routes that connect it, then test reachability from each intended boundary. The [practical subnetting guide](https://medium.com/@bektiaw/ip-addressing-and-subnetting-the-networking-basics-you-actually-need-9a1b5f3614cd) and [AWS subnet design overview](https://medium.com/devsecops-community/subnet-design-101-save-yourself-the-headache-6619708016e9) reinforce these planning steps.

For worked binary-to-CIDR splitting and Variable Length Subnet Masking (VLSM), continue to [CIDR, Subnetting, and VLSM Step-by-Step](17-cidr-subnetting-vlsm-worked.md).
