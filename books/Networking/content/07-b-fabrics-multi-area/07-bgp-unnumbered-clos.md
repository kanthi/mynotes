---
title: 'BGP Unnumbered in Clos Fabrics (RFC 5549 / RFC 8950)'
---

# BGP Unnumbered in Clos Fabrics (RFC 5549 / RFC 8950)

Assigning `/30` or `/31` IPv4 transit subnets to every point-to-point link in a Clos fabric creates thousands of IPv4 addresses that serve no application purpose, complicate IPAM, and force per-interface neighbor statements in every switch configuration. BGP unnumbered—combining IPv6 link-local neighbor discovery with RFC 8950 (which obsoleted RFC 5549)—eliminates transit IPv4 addressing entirely while keeping full IPv4 and EVPN reachability.

![BGP RFC 8950 advertising IPv4 NLRI with IPv6 link-local next hop](../../images/diagram-bgp-rfc8950-ipv6-next-hop.svg)

## Protocol Mechanics: IPv6 Link-Local + RFC 8950

BGP unnumbered relies on two independent standards working together:

1. **Neighbor Discovery via IPv6 Router Advertisements (RFC 4861)**:
   - Every fabric interface enables IPv6 (`fe80::/64` link-local address auto-generated from EUI-64 or stable-privacy).
   - Both sides transmit ICMPv6 Router Advertisements (RAs) at fast intervals (typically 3–10 seconds in datacenter profiles).
   - When a switch receives an RA on `eth1`, it learns the peer's `fe80::` link-local address and automatically initiates a TCP/179 BGP session to that link-local address scoped to `eth1`.

2. **Extended Next-Hop Encoding (RFC 8950)**:
   - In standard MP-BGP (RFC 4760), an IPv4 unicast NLRI (`AFI=1, SAFI=1`) expects a 4-byte IPv4 next hop.
   - During the BGP `OPEN` exchange, both peers advertise **Capability Code 5** (Extended Next Hop Encoding) for `(AFI=1, SAFI=1, Next-Hop AFI=2)`.
   - Once negotiated, the speaker encodes IPv4 prefixes in `MP_REACH_NLRI` with a **16-byte (or 32-byte) IPv6 link-local next hop**.
   - The receiving kernel or ASIC installs the IPv4 route with an IPv6 link-local gateway (`via inet6 fe80::... dev eth1`), resolving the peer's MAC address via IPv6 Neighbor Discovery (NS/NA) instead of IPv4 ARP.

> [!NOTE]
> Even though the BGP session and next hops use IPv6 link-local addresses, every switch still retains a `/32` IPv4 loopback (`Loopback0` / `lo`) for its `bgp router-id`, VXLAN VTEP source IP, and management/telemetry reachability.

## Production Configuration Patterns

### FRRouting (SONiC / Cumulus / Linux)

With `frr defaults datacenter`, FRR automatically enables fast RA intervals on interfaces bound to unnumbered BGP neighbors and activates `capability extended-nexthop`:

```text
frr defaults datacenter
hostname leaf1
!
interface lo
 ip address 10.255.1.1/32
!
interface eth1
 no ipv6 nd suppress-ra
 ipv6 nd ra-interval 3
!
interface eth2
 no ipv6 nd suppress-ra
 ipv6 nd ra-interval 3
!
router bgp 65101
 bgp router-id 10.255.1.1
 bgp bestpath as-path multipath-relax
 neighbor SPINES peer-group
 neighbor SPINES remote-as external
 neighbor SPINES capability extended-nexthop
 neighbor eth1 interface peer-group SPINES
 neighbor eth2 interface peer-group SPINES
 !
 address-family ipv4 unicast
  network 10.255.1.1/32
  maximum-paths 64
 exit-address-family
 !
 address-family l2vpn evpn
  neighbor SPINES activate
  advertise-all-vni
 exit-address-family
```

### Linux Kernel Requirements for IPv4-via-IPv6 Next Hops

When running FRR on bare-metal Linux or inside containers, the kernel must allow IPv4 forwarding and accept RAs/link-local routes:

```bash
# Enable IPv4 and IPv6 forwarding
sysctl -w net.ipv4.ip_forward=1
sysctl -w net.ipv6.conf.all.forwarding=1

# Verify kernel installed IPv4 routes with IPv6 link-local next hops (requires Linux >= 4.19)
ip -4 route show 10.255.1.2
# Expected output:
# 10.255.1.2 nhid 42 via inet6 fe80::42:acff:fe11:2 dev eth1 proto bgp metric 20
```

> [!IMPORTANT]
> On Linux hosts with `forwarding=1`, the kernel ignores incoming ICMPv6 RAs by default unless `accept_ra` is `2` or the routing daemon (FRR `zebra`) listens directly to raw ICMPv6 RA sockets. Always verify `ip -6 neigh show dev eth1` shows `REACHABLE` for the peer's link-local address.

## Inspecting RFC 8950 Capabilities and Next Hops

Verify that Capability Code 5 was negotiated on both peers and check how the FIB resolves the next hop:

```bash
# 1. Confirm Extended Next Hop capability (RFC 8950) is advertised and received
vtysh -c "show bgp neighbors eth1" | grep -A 4 "Extended nexthop"

# 2. Inspect BGP table next-hop encoding (shows interface + fe80:: address)
vtysh -c "show bgp ipv4 unicast 10.255.1.2/32"

# 3. Verify ICMPv6 RA exchange on the wire
tcpdump -ni eth1 -c 4 "icmp6 && (ip6[40] == 134 || ip6[40] == 133)"
```

## Why Unnumbered Simplifies Zero-Touch Provisioning (ZTP)

In a numbered Clos, swapping a leaf or adding a spine requires generating a unique `/31` pair per cable and updating configuration templates whenever a cable moves between ports. With BGP unnumbered:

- **Port-agnostic spine configs**: A spine template simply lists `neighbor swp1..swp64 interface peer-group LEAVES` with `remote-as external`. Any leaf plugged into any port establishes BGP automatically.
- **Zero IPv4 address exhaustion**: A 10,000-link fabric consumes **zero** IPv4 transit prefixes.
- **Deterministic traceroute**: Because transit interfaces have no IPv4 addresses, `traceroute` from a host either uses the switch's `Loopback0` IP (via ICMPv4 `Time Exceeded` source-address selection on Linux/EOS/SONiC) or displays the router's loopback cleanly.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Resolution |
| :--- | :--- | :--- | :--- |
| **BGP stuck in `Active`; no peer IP discovered** | `show bgp summary` shows `eth1` with `0` messages | Peer has `ipv6 nd suppress-ra` enabled or IPv6 disabled on the interface | Remove `suppress-ra` and ensure link-local `fe80::` exists on both ends |
| **BGP `Established`, but IPv4 routes rejected** | `show bgp ipv4 unicast` shows `invalid` next hop or `0` prefixes received | One side lacks `capability extended-nexthop` (RFC 8950) | Enable `extended-nexthop` (FRR) or `next-hop address-family ipv6 originate` (EOS) |
| **ICMPv4 `Time Exceeded` / `Fragmentation Needed` uses wrong source IP** | `traceroute` or PMTUD fails when a switch has no IPv4 on transit interfaces | Switch picks an unroutable interface IP or fails to generate ICMPv4 error | Configure `ip icmp source-interface lo` (or Linux `net.ipv4.icmp_errors_use_inbound_ifaddr=0` with loopback) |
| **Duplicate link-local MAC collision** | Flapping BGP or `DADFAILED` on `eth1` | Virtual lab bridges or cloned VMs share identical MAC addresses | Assign unique MACs per interface or enable RFC 7217 stable-privacy link-local generation |

> [!CAUTION]
> Never filter ICMPv6 Type 133 (Router Solicitation), Type 134 (Router Advertisement), Type 135 (Neighbor Solicitation), or Type 136 (Neighbor Advertisement) on fabric interface ACLs. Blocking link-local ICMPv6 immediately breaks both BGP unnumbered neighbor discovery and next-hop MAC resolution.
