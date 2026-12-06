---
title: '19. End-to-End Walkthrough: How a Host Gets Online'
---

# End-to-End Walkthrough: How a Host Gets Online

Bringing a fresh host onto an Ethernet network and passing its first application packet requires a strict dependency chain: physical link negotiation, Layer 2 attachment, Layer 3 address assignment and conflict detection, default gateway and DNS provisioning, neighbor MAC resolution, and—on private networks—stateful NAT tracking.

![End-to-end sequence of a host coming online from link-up to first web request](../../images/diagram-host-online-sequence.svg)

## Phase 1: Physical Link and Layer 2 Attachment

1. **Link Up (`LOWER_UP`)**: When a cable is plugged in or a virtual NIC attaches, PHY auto-negotiation (IEEE 802.3 Clause 28/73) agrees on speed, duplex, and FEC. The kernel transitions the interface from `NO-CARRIER` to `LOWER_UP`.
2. **Port Access Control (Optional 802.1X)**: On enterprise access switches, the port starts in an unauthorized state allowing only EAPoL frames (`EtherType 0x888e`). The host's `wpa_supplicant` authenticates via EAP-TLS before the switch opens the VLAN.
3. **Spanning Tree Convergence**: If the switch port lacks `portfast` / `edge` configuration, STP holds the port in `DISCARDING`/`LEARNING` for 30 seconds before forwarding frames—long enough for early DHCP requests to time out.

```bash
# Verify physical link state, speed, duplex, and carrier transitions
ip -s link show dev eth0
ethtool eth0 | grep -E 'Speed:|Duplex:|Link detected:'
```

## Phase 2: IPv4 Bootstrap (DHCP DORA + ACD)

Without a static IP, an IPv4 host runs DHCP (UDP client port `68` -> server port `67`) using broadcast (`255.255.255.255` and `ff:ff:ff:ff:ff:ff`):

1. **`DHCPDISCOVER`**: Client broadcasts a request for configuration, including its MAC address and Parameter Request List (Option 55: subnet mask, router, DNS servers, domain search, MTU).
2. **`DHCPOFFER`**: One or more DHCP servers (or local L3 relays forwarding via `giaddr`) offer an available lease, e.g., `192.168.10.42/24`, gateway `192.168.10.1`, DNS `192.168.10.1`.
3. **`DHCPREQUEST`**: Client broadcasts acceptance of one specific server's offer (Option 54 Server Identifier) so other servers release their tentative reservations.
4. **`DHCPACK`**: Server commits the lease and returns lease duration (`T1` renewal at 50%, `T2` rebinding at 87.5%).
5. **Address Conflict Detection (RFC 5227)**: Before binding `192.168.10.42`, the host sends **ARP Probes** (sender IP `0.0.0.0`, target IP `192.168.10.42`) to confirm no other host already holds that address, followed by **ARP Announcements** (gratuitous ARP) to update switch/router caches.

## Phase 3: IPv6 Bootstrap (RS / RA / SLAAC and DAD)

IPv6 bootstrap runs over ICMPv6 without broadcast:

1. **Link-Local Address**: The host immediately derives an `fe80::/64` address from its interface identifier (RFC 7217 stable opaque IIDs on modern Linux/macOS, not raw EUI-64 MACs) and joins solicited-node multicast `ff02::1:ffXX:XXXX`.
2. **Duplicate Address Detection (DAD)**: The host sends a Neighbor Solicitation (NS) for its tentative `fe80::...` address with source `::`. If no Neighbor Advertisement (NA) replies, the link-local address becomes `preferred`.
3. **Router Solicitation (RS) -> Router Advertisement (RA)**: The host sends an RS to `ff02::2` (all-routers multicast). The local router replies with an RA containing:
   - Global prefix(es) (e.g., `2001:db8:10::/64`) with `A` (autonomous SLAAC) flag.
   - `M` (Managed) and `O` (Other) flags indicating whether to run stateful DHCPv6 for addresses or stateless DHCPv6 for options.
   - Recursive DNS Server (**RDNSS**, RFC 8106) and Search List (**DNSSL**) options.
   - Router lifetime and link MTU.
4. **Global DAD**: The host forms its global IPv6 address(es) (plus RFC 8981 temporary privacy addresses for outbound connections) and runs DAD again before using them.

```bash
# Inspect assigned IPv4/IPv6 addresses, tentative/dadfailed flags, and lifetimes
ip -4 addr show dev eth0
ip -6 addr show dev eth0
```

## Phase 4: Routing Table and DNS Configuration

Network managers (`systemd-networkd`, `NetworkManager`, `netplan`) apply the received parameters to the kernel and local resolver:

```bash
# Inspect IPv4 and IPv6 routing tables
ip -4 route show
ip -6 route show

# Inspect active DNS servers and per-link split-DNS configuration
resolvectl status eth0
```

A healthy dual-stack host shows a default route (`default via 192.168.10.1 dev eth0` and `default via fe80::1 dev eth0`) plus connected subnet routes.

## Phase 5: Gateway Resolution and First Outbound Packet

When the user runs `curl https://example.com`:

1. **DNS Query**: The host sends a DNS query for `example.com` (`A`/`AAAA`/`HTTPS`) to the provisioned resolver. If the resolver is off-subnet, the packet is routed via the default gateway.
2. **Next-Hop MAC Resolution**: Before transmitting any packet to `192.168.10.1` (or `fe80::1`), the kernel checks its neighbor cache (`ip neigh show`). If missing (`INCOMPLETE`), it queues the packet and sends an **ARP Request** (IPv4) or **ICMPv6 Neighbor Solicitation** (IPv6) for the gateway's MAC address.
3. **L2 Encapsulation**: Once the gateway replies with its MAC, the kernel wraps the IP packet in an Ethernet frame with `dst_mac = gateway_mac` and `src_mac = host_mac` and pushes it to the NIC TX ring.
4. **NAT & Connection Tracking**: On a private RFC 1918 network, the default gateway's `nf_conntrack` records the 5-tuple, rewrites `src_ip` to its public WAN IP (SNAT), and forwards the packet upstream.

```bash
# Watch the entire online bootstrap sequence in real time on eth0
sudo tcpdump -i eth0 -n -e '(port 67 or port 68) or arp or (icmp6 and (ip6[40] == 133 or ip6[40] == 134 or ip6[40] == 135 or ip6[40] == 136)) or port 53'
```

## Production Failure Modes

| Symptom | Root Cause | Diagnostic Check |
| :--- | :--- | :--- |
| Link stays `NO-CARRIER` | Bad cable, SFP speed/FEC mismatch, or admin-down port | `ethtool eth0`, check `port` transceiver DOM levels |
| APIPA `169.254.x.x` or no IPv4 | DHCP pool exhausted, VLAN mismatch, or STP blocking >30s | `tcpdump` shows `DHCPDISCOVER` with no `DHCPOFFER` |
| `dadfailed` on IPv6 address | Duplicate static IPv6 or broken L2 hairpin/loop reflecting NS packets back | `ip -6 addr show` displays `tentative dadfailed` |
| IP assigned, `ping 8.8.8.8` fails (`Destination Host Unreachable`) | Missing default route or gateway not replying to ARP/NS | `ip route get 8.8.8.8` and `ip neigh show` (`FAILED` / `INCOMPLETE`) |
| `ping 1.1.1.1` works, `curl https://example.com` fails | Unreachable DNS server, broken DoT/DoH, or captive portal intercepting DNS | `resolvectl query example.com` vs `dig @1.1.1.1 example.com` |
