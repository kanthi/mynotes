---
title: 'DHCPv6 Prefix Delegation: How a CPE Router Gets Its /56 and What It Must Do
  With It'
---
# DHCPv6 Prefix Delegation: How a CPE Router Gets Its /56 and What It Must Do With It

SLAAC gives an individual host a `/64` on a single link, but a router—whether a home CPE, a branch firewall, or a lab gateway—needs **routed prefixes** for its downstream LANs and VLANs. **DHCPv6 Prefix Delegation (DHCPv6-PD)** (RFC 8415) is the standard protocol an ISP or upstream router uses to lease an entire aggregate prefix (typically a `/56` or `/48` per BCOP-690) to a requesting router.

## The DHCPv6-PD Exchange

The requesting router (CPE) acts as a DHCPv6 **client** on its WAN interface, communicating with the ISP's BNG/BRAS (DHCPv6 **server** or **relay**) over UDP port `547` (server) and `546` (client) using link-local addresses and the `ff02::1:2` (`All_DHCP_Relay_Agents_and_Servers`) multicast group.

1. **`Solicit`:** The CPE sends a `Solicit` containing an **`IA_PD`** (Identity Association for Prefix Delegation, Option 25) option—optionally hinting at a preferred prefix length (e.g., `::/56`)—plus an `ORO` (Option Request Option) for DNS servers (`RDNSS`).
2. **`Advertise`:** The ISP server replies with an `Advertise` containing an `IA_PD` with an **`IAPREFIX`** (Option 26) specifying the delegated prefix (e.g., `2001:db8:abcd:1200::/56`), `Preferred Lifetime`, and `Valid Lifetime`.
3. **`Request`:** The CPE confirms its selection.
4. **`Reply`:** The ISP server commits the lease and—crucially—**installs a route in its routing table** for `2001:db8:abcd:1200::/56` pointing to the CPE's WAN link-local address (or `IA_NA` WAN address if one was also leased).

```text
[ISP BNG] <==== Solicit / Advertise / Request / Reply (IA_PD) ====> [CPE WAN]
  |                                                                    |
  +-- Route: 2001:db8:abcd:1200::/56 via fe80::cpe%wan0                +-- Receives /56
```

> [!NOTE]
> A CPE WAN interface does **not** need a global `IA_NA` address for DHCPv6-PD to work. Many ISPs delegate a `/56` over link-local `fe80::/64` only, saving an address and simplifying WAN numbering (or letting the CPE borrow a `/64` from its own `/56` if it needs a global WAN IP).

## Four Mandatory Actions on the CPE Router

Receiving `2001:db8:abcd:1200::/56` is only half the job. Per **RFC 7084** (Basic Requirements for IPv6 Customer Edge Routers), the CPE must execute four steps:

### 1. Carve the `/56` into `/64` Subnets

A `/56` yields **256** standard `/64` subnets (`00` through `ff` in the 7th/8th hextet boundary: `2001:db8:abcd:1200::/64` through `2001:db8:abcd:12ff::/64`). Assign one distinct `/64` to each downstream LAN, guest VLAN, or IoT VLAN.

> [!CAUTION]
> **Never** assign the `/56` directly to a LAN interface. SLAAC (`A=1` in Router Advertisements) only works on `/64` prefixes. Assigning a `/56` directly to a bridge breaks SLAAC on Android, iOS, macOS, and Linux clients.

### 2. Send Router Advertisements on Each LAN

For every downstream `/64`, the CPE must send ICMPv6 Router Advertisements (RAs) with `A=1` (Autonomous Address Configuration) and `L=1` (On-link) so LAN hosts auto-configure global addresses via SLAAC, learn the CPE's link-local address as their default gateway, and receive `RDNSS` DNS resolvers.

### 3. Install a Null/Blackhole Route for the Aggregate `/56`

This is the most commonly missed requirement (RFC 7084, Requirement L-3 / WPD-5). Suppose the CPE receives `2001:db8:abcd:1200::/56` and only assigns `:1200::/64` and `:1201::/64` to two LANs, leaving `:1202::/64` through `:12ff::/64` unused.

If an external scanner sends a packet to `2001:db8:abcd:1299::1`:
1. The ISP BNG matches `2001:db8:abcd:1200::/56` and forwards the packet to the CPE.
2. **Without a blackhole route**, the CPE has no specific route for `:1299::/64`, so it matches its `::/0` default route and sends the packet **back to the ISP BNG**.
3. The ISP BNG sends it right back to the CPE, creating a **ping-pong routing loop** across the WAN link until the IPv6 Hop Limit reaches `0`.

Adding an `unreachable` or `blackhole` route for `2001:db8:abcd:1200::/56` at a higher metric (lower preference) than the connected `/64` LAN routes terminates packets for unassigned subnets immediately at the CPE.

### 4. Handle Dynamic Renumbering Cleanly

Consumer ISPs often rotate delegated prefixes after PPPoE/link flaps. Per **RFC 9096**, when the delegated `/56` changes, the CPE must:
- Continue advertising the **old** `/64`s in RAs with **`Preferred Lifetime = 0`** (deprecating them while keeping existing TCP connections alive briefly) until their valid lifetime expires.
- Immediately advertise the **new** `/64`s with normal lifetimes.

## Practical Configuration (`systemd-networkd`)

`systemd-networkd` (v246+) implements full DHCPv6-PD client + automatic `/64` subnet allocation + RA emission natively without needing `radvd` or `wide-dhcpv6`.

**WAN interface (`/etc/systemd/network/10-wan.network`):**

```ini
[Match]
Name=eth0

[Network]
DHCP=ipv6
IPv6AcceptRA=yes

[IPv6AcceptRA]
# Request PD even if the upstream RA does not set the M/O flags
DHCPv6Client=always

[DHCPv6]
PrefixDelegationHint=::/56
UseDelegatedPrefix=yes
```

**Downstream LAN interface (`/etc/systemd/network/20-lan.network`):**

```ini
[Match]
Name=br-lan

[Network]
IPv6SendRA=yes
DHCPPrefixDelegation=yes

[DHCPPrefixDelegation]
UplinkInterface=eth0
SubnetId=0x01
Announce=yes
```

Add the RFC 7084 loop-prevention blackhole route if your router daemon does not install one automatically (Linux `iproute2`):

```bash
# Install blackhole/unreachable route for the aggregate /56 at metric 1024
# Specific /64 LAN routes (metric 256) remain more specific and win
sudo ip -6 route replace unreachable 2001:db8:abcd:1200::/56 metric 1024
```

### Verifying Prefix Delegation State

```bash
# Check delegated prefix and LAN /64 routes
ip -6 route show

# Inspect DHCPv6-PD lease details in systemd-networkd
networkctl status eth0

# Capture DHCPv6 Solicit/Advertise/Request/Reply on WAN
sudo tcpdump -ni eth0 'udp port 546 or udp port 547' -vv
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **WAN/LAN routing loop** | High WAN bandwidth spike during IPv6 scans; `traceroute6` bounces between CPE and ISP | Missing `unreachable`/`blackhole` route for the aggregate `/56` on the CPE | Install `ip -6 route add unreachable <prefix>/56` on the CPE |
| **DHCPv6-PD times out** | CPE gets link-local/SLAAC on WAN, but never receives a `/56` | Host firewall drops inbound `udp/546` from `fe80::/10` | Permit `udp sport 547 dport 546` from `fe80::/10` on the WAN input chain |
| **CPE stalls on `IA_NA`** | ISP ignores `Solicit` or returns `NoAddrsAvail` | CPE requests both `IA_NA` and `IA_PD`, but ISP only delegates `IA_PD` | Configure client in PD-only mode (`WithoutRA=solicit` / `ia-pd` only) |
| **Stale prefix after ISP reboot** | Clients keep old IPv6 addresses and lose internet after WAN reconnect | CPE replaced `/64` without sending `Preferred Lifetime = 0` RA for old prefix | Enable RFC 9096 deprecation or use `systemd-networkd` / OpenWrt `odhcpd` |
