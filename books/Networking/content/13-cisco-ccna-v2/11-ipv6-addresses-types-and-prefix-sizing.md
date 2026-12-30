# Lesson 11 — IPv6 Addresses, Types and Prefix Sizing

## Why this matters on the exam

CCNA 200-301 v2.0 tests IPv6 compression/expansion, address type recognition (`2000::/3`, `fc00::/7`, `fe80::/10`, `ff00::/8`), and `/48 → /56 → /64` enterprise prefix planning.

## Why a new address

IPv4's 32-bit space (~4.3 billion addresses) is exhausted, forcing complex multi-layer NAT. **IPv6** uses **128 bits** ($3.4 \times 10^{38}$ addresses), restoring end-to-end reachability, eliminating Layer 2 broadcasts, simplifying headers, and enabling stateless autoconfiguration (SLAAC).

## Two rules make it short

An IPv6 address is **8 groups (hextets)** of 4 hex digits separated by colons (`:`). Two lossless shortening rules apply:
1. **Omit leading zeros** inside any hextet (`0db8` → `db8`, `0000` → `0`). Never drop trailing zeros (`0100` → `100`, not `1`).
2. **Replace one longest contiguous run of all-zero hextets with `::`**—usable **only once** per address (RFC 5952 prefers shortening the leftmost longest run of 2+ zero hextets).

### Worked example: back to the full form

Expand `2001:db8:acad::1:a0`:
1. Count visible hextets: 5 (`2001`, `db8`, `acad`, `1`, `a0`). Missing hextets = `8 - 5 = 3` (`0000:0000:0000`).
2. Pad each hextet to 4 digits with leading zeros:
   `2001:0db8:acad:0000:0000:0000:0001:00a0`.

## The parts of an address

A standard Global Unicast Address splits cleanly at `/64`:
- **Global Routing Prefix (typically 48 bits):** Assigned by ISP/RIR to the organization (e.g., `2001:db8:1000::/48`).
- **Subnet ID (16 bits):** Identifies up to **65,536** `/64` LANs inside the organization.
- **Interface ID (64 bits):** Identifies the host interface (SLAAC requires `/64`).

## Which prefix for what

| Prefix Length | Standard Use |
|---|---|
| `/48` | Enterprise site or organization allocation |
| `/56` | Small branch office or residential ISP delegation (256 `/64` subnets) |
| `/64` | Every standard Ethernet/Wi-Fi LAN (required for SLAAC) |
| `/127` | Point-to-point router transit link (RFC 6164, avoids neighbor cache exhaustion) |
| `/128` | Single host route or router Loopback (`::1/128` is loopback) |

## Types of addresses

| Address Type | Prefix | IPv4 Equivalent | Scope / Notes |
|---|---|---|---|
| **Global Unicast (GUA)** | `2000::/3` (`2xxx:` / `3xxx:`) | Public IPv4 | Globally routable on the Internet |
| **Unique Local (ULA)** | `fc00::/7` (`fd00::/8` in practice) | RFC 1918 Private | Internal-only; not routed on public Internet |
| **Link-Local (LLA)** | `fe80::/10` | APIPA (but mandatory!) | Valid only on one link; never forwarded by routers |
| **Multicast** | `ff00::/8` | `224.0.0.0/4` | Replaces broadcast (`ff02::1` all nodes, `ff02::2` all routers) |
| **Anycast** | Drawn from GUA space | Anycast IPv4 | Same IP assigned to multiple routers; nearest responds |
| **Loopback / Unspecified** | `::1/128` / `::/128` | `127.0.0.1` / `0.0.0.0` | Local stack test / unspecified source |

## Link-local addresses are different

Every IPv6-enabled interface **automatically** generates a `fe80::/10` link-local address. Unlike IPv4 APIPA, link-local addresses are **mandatory and permanent**: Neighbor Discovery (NDP), default gateways, and routing protocols (OSPFv3) use `fe80::` as next-hop addresses! On routers, engineers often configure clean static link-local addresses (`ipv6 address fe80::1 link-local`) so `show ipv6 route` is easy to read.

### Use case: one /48 for forty sites

NetCo receives `2001:db8:42::/48` from its ISP for HQ and 40 branches. Assigning each site a `/56` (using the first two hex digits of the Subnet ID: `01` for HQ, `02` for Branch-1, ..., `29` for Branch-40) supports up to **256 sites**, each with **256 `/64` VLANs**—leaving room for 5x growth while summarizing cleanly on `/56` boundaries.

## Summary

IPv6 trades IPv4's tight subnet math for a clean 128-bit hierarchy built on `/48` sites, `/64` LANs, mandatory `fe80::` link-locals, and multicast instead of broadcast.

## Key Takeaways

- `::` may appear **at most once** in an IPv6 address.
- Memorize the four key prefixes: `2000::/3` (GUA), `fc00::/7` (ULA), `fe80::/10` (Link-Local), `ff00::/8` (Multicast).
- IPv6 has **no broadcast**; `ff02::1` reaches all nodes on the link, and `ff02::2` reaches all routers.

## Exercise

### Exercise 11 — Write an IPv6 plan

1. Given `2001:db8:cafe::/48`, assign `/64` prefixes to NetCo HQ VLAN 10 (`2001:db8:cafe:10::/64`), VLAN 20 (`:20::/64`), VLAN 30 (`:30::/64`), and WAN link (`2001:db8:cafe:ff01::/64`).
2. In Packet Tracer, enable `ipv6 unicast-routing` on `HQ-R1`, assign `2001:db8:cafe:10::1/64` and `fe80::1 link-local` to `G0/0`, and verify with `show ipv6 interface brief`.

## Quiz

### Quiz 11 — IPv6 addresses

1. Which is the shortest valid RFC 5952 representation of `2001:0db8:0000:0000:0001:0000:0000:00a0`?
   - A. `2001:db8::1::a0`
   - B. `2001:db8::1:0:0:a0`
   - C. `2001:db8:0:0:1::a`
   - D. `2001:0db8::1:0:0:a0`
2. Which IPv6 address type is mandatory on every IPv6 interface and is never forwarded by routers?
   - A. Global Unicast (`2000::/3`)
   - B. Unique Local (`fd00::/8`)
   - C. Link-Local (`fe80::/10`)
   - D. Multicast (`ff00::/8`)
3. What is the IPv6 multicast address for **All Routers** on the local link?
   - A. `ff02::1`
   - B. `ff02::2`
   - C. `ff02::5`
   - D. `fe80::1`
4. Why is `/64` the standard prefix length for IPv6 end-user LANs?
   - A. Routers cannot route prefixes longer than `/64`
   - B. SLAAC requires a 64-bit Interface ID
   - C. IPv6 only has 64 bits total
   - D. Ethernet MAC addresses are 64 bits

### Quiz 11 — Answer key and explanations

1. **B** — `::` can be used only once (eliminating A); leftmost longest zero run is compressed, trailing zero in `a0` must stay (eliminating C).
2. **C** — Link-Local (`fe80::/10`) is auto-generated on every IPv6 interface and stays strictly on-link.
3. **B** — `ff02::1` = All Nodes; `ff02::2` = All Routers; `ff02::5` = All OSPFv3 Routers.
4. **B** — Stateless Address Autoconfiguration (SLAAC) builds a 64-bit Interface ID, requiring a `/64` subnet prefix.
