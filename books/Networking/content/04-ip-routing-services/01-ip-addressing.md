---
title: IP Addressing
---

# IP Addressing

IP addressing provides the hierarchical Layer 3 naming and topological location system that allows routers to aggregate millions of destinations into compact forwarding tables. Every IP address encodes two parts separated by a variable bit boundary: a **network prefix** (used by routers for forwarding) and a **host interface identifier** (used on the local link).

## Binary Structure and Longest Prefix Match

An **IPv4 address** is an unsigned 32-bit integer written as four dotted decimal octets (`192.0.2.10`). An **IPv6 address** is a 128-bit integer written as eight 16-bit hexadecimal groups (`2001:db8:85a3::8a2e:370:7334`), where `::` compresses a single contiguous run of zero groups.

**CIDR (Classless Inter-Domain Routing)** replaces obsolete fixed Class A/B/C boundaries with an explicit `/prefix` length (e.g., `/24` = 24 network bits, 8 host bits). When a router forwards a packet, it evaluates all matching routes in its Forwarding Information Base (FIB) and selects the **Longest Prefix Match (LPM)**—the route with the highest `/prefix` length (most specific match).

## IPv4 Addressing Ranges and Operational Conventions

| CIDR Range | RFC | Purpose and Operational Notes |
| :--- | :--- | :--- |
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | RFC 1918 | Private enterprise/campus space; not globally routable |
| `100.64.0.0/10` | RFC 6598 | Shared Address Space (CGNAT, Tailscale/overlay VPNs) |
| `127.0.0.0/8` | RFC 1122 | Host-local loopback (`127.0.0.1`) |
| `169.254.0.0/16` | RFC 3927 | Link-local / APIPA (also AWS/GCP/Azure metadata `169.254.169.254`) |
| `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24` | RFC 5737 | Documentation and lab example blocks |

### Point-to-Point Links (`/31`) and Loopbacks (`/32`)

- **`/31` (RFC 3021):** Traditional subnets reserve the first address (network ID) and last address (directed broadcast), leaving a `/30` (`4` addresses) with only `2` usable host IPs (`50%` waste). On point-to-point router links, `/31` uses both addresses (`10.0.0.0` and `10.0.0.1`) as valid host endpoints, doubling address efficiency.
- **`/32` Host Routes:** Assigned to router **Loopback** interfaces (`lo`) for BGP peering, OSPF/IS-IS Router IDs, and VXLAN VTEP source IPs so the endpoint stays reachable regardless of which physical interface fails.

## IPv6 Addressing Architecture (RFC 4291)

IPv6 eliminates NAT scarcity while enforcing strict prefix-length conventions:

- **Global Unicast Addresses (`2000::/3`):** Internet-routable addresses. Enterprises receive `/48` (or `/32`) allocations from RIRs/ISPs, dedicating bits `48–63` as a 16-bit **Subnet ID** (`65,536` subnets of `/64` each).
- **Unique Local Addresses (`fc00::/7`, specifically `fd00::/8`):** Private IPv6 space (RFC 4193). Always generate a cryptographically random 40-bit Global ID (`fdXX:XXXX:XXXX::/48`) rather than `fd00::/48` to avoid collisions during VPN peering or mergers.
- **Link-Local Addresses (`fe80::/10`):** Mandatory on every IPv6-enabled interface (`fe80::/64`). Non-routable off-link; used exclusively for Neighbor Discovery (NDP), SLAAC Router Advertisements, and routing protocol next-hops (OSPFv3, BGP unnumbered). Requires a **zone index** (`fe80::1%eth0`) when referenced from a host.
- **The `/64` Boundary:** SLAAC (Stateless Address Autoconfiguration) requires a `/64` prefix. Never subnet user LANs smaller than `/64`.
- **`/127` for Point-to-Point Links (RFC 6164):** Router-to-router links use `/127` (or `/126`) rather than `/64` to prevent **NDP neighbor-cache exhaustion attacks**, where an external scanner pings random addresses inside a `/64` transit subnet and forces routers to queue NDP solicitations for nonexistent hosts.
- **Interface Identifiers (IIDs):** Legacy **EUI-64** embeds the NIC's 48-bit MAC address directly into the lower 64 bits (leaking hardware identity across networks). Modern Linux/Windows/macOS hosts use **RFC 7217** opaque stable IIDs (hashed per-prefix) for servers and **RFC 8981** temporary privacy addresses for outbound client connections.

## VLSM Subnetting and Route Summarization

Variable Length Subnet Masking (VLSM) allocates prefixes sized to each segment's host count, aligned strictly on power-of-two boundaries, and groups contiguous blocks under a single **summary route** to keep core routing tables small.

| Prefix | Total IPs | Usable Hosts | Netmask |
| :--- | :--- | :--- | :--- |
| `/24` | `256` | `254` | `255.255.255.0` |
| `/25` | `128` | `126` | `255.255.255.128` |
| `/26` | `64` | `62` | `255.255.255.192` |
| `/27` | `32` | `30` | `255.255.255.224` |
| `/28` | `16` | `14` | `255.255.255.240` |
| `/30` | `4` | `2` | `255.255.255.252` |
| `/31` | `2` | `2` (P2P) | `255.255.255.254` |

## Runnable Addressing Calculator and Linux Verification

Python's built-in `ipaddress` module validates VLSM allocations, detects overlaps, and computes exact route summaries:

```python
#!/usr/bin/env python3
import ipaddress

supernet = ipaddress.ip_network("10.20.0.0/22")
# Allocate a /24 for servers, a /25 for Wi-Fi, and two /31 transit links
subnets = list(supernet.subnets(new_prefix=24))
servers = subnets[0]                           # 10.20.0.0/24
wifi, *rest = subnets[1].subnets(new_prefix=25) # 10.20.1.0/25
p2p_links = list(rest[0].subnets(new_prefix=31))[:2]

print(f"Servers: {servers} ({servers.num_addresses - 2} hosts)")
print(f"Wi-Fi:   {wifi} ({wifi.num_addresses - 2} hosts)")
for idx, link in enumerate(p2p_links):
    print(f"P2P-{idx}:   {link} -> {list(link.hosts())}")

# Summarize contiguous /24 blocks back into a single aggregate
agg = list(ipaddress.collapse_addresses([
    ipaddress.ip_network("10.20.2.0/24"),
    ipaddress.ip_network("10.20.3.0/24"),
]))
print(f"Summary: {agg}")
```

On a Linux host, verify active IPv4/IPv6 addresses, scopes, and exact LPM route selection:

```bash
# Show IPv4 and IPv6 addresses with scope and lifetime (SLAAC preferred/valid)
ip -br addr show
ip -6 addr show scope global

# Query the kernel's exact LPM route and source IP selection for a destination
ip route get 198.51.100.42
ip -6 route get 2001:db8:1::10
```

## Production Addressing Failure Modes

- **Overlapping RFC 1918 Space:** Assigning `192.168.1.0/24` or `10.0.0.0/16` by default across branch offices, cloud VPCs, and Kubernetes Pod/Service CIDRs creates unroutable collisions when connecting sites over VPN or WireGuard. Reserve distinct `/16` regional blocks upfront in an IPAM source of truth.
- **Unaggregated Route Leaks:** Advertising dozens of individual `/28`–`/32` host prefixes instead of a single `/22` summary bloats BGP/IGP tables and triggers constant SPF/BGP churn whenever a single access link flaps. Always pair edge aggregation with a **discard/null0 summary route** to prevent forwarding loops for unassigned IPs inside the aggregate.
- **IPv4 `/31` Incompatibility on Legacy Appliances:** While Linux, FRR, Arista EOS, Cisco IOS-XE, and Juniper Junos support RFC 3021 `/31` links natively, some legacy firewalls and IPMI/BMC interfaces reject `.0` or `.255` host addresses. Test `/31` compatibility before automating transit allocations.
