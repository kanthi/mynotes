---
title: ICMP and Path Diagnostics
---

# ICMP and Path Diagnostics

Internet Control Message Protocol (ICMPv4 in RFC 792, ICMPv6 in RFC 4443) is the control-plane feedback channel of IP. Routers and destination hosts use ICMP to report unreachable destinations, expired hop limits, oversized packets, and parameter errors. Blocking all ICMP at a firewall breaks Path MTU Discovery, hides routing loops, and turns clean failures into silent blackholes.

## ICMPv4 vs. ICMPv6 Message Types

ICMPv4 rides inside IPv4 (`protocol = 1`); ICMPv6 rides inside IPv6 (`next header = 58`). In IPv6, ICMPv6 also carries Neighbor Discovery (NDP) and Multicast Listener Discovery (MLD), making indiscriminate ICMPv6 filtering fatal to link-layer connectivity.

| Purpose | ICMPv4 Type / Code | ICMPv6 Type / Code | Diagnostic Significance |
| --- | --- | --- | --- |
| Echo Request / Reply | Type `8` / Type `0` | Type `128` / Type `129` | Basic reachability (`ping`) |
| Destination Unreachable | Type `3` (Codes `0–15`) | Type `1` (Codes `0–6`) | Distinguishes net/host/port/admin unreachability |
| Fragmentation Needed / Packet Too Big | Type `3`, Code `4` | Type `2`, Code `0` | **Critical for PMTUD**: carries next-hop MTU |
| Time Exceeded | Type `11`, Code `0` (TTL) | Type `3`, Code `0` (Hop Limit) | Powers `traceroute` / `mtr`; signals routing loops |
| Redirect | Type `5` | Type `137` | Off-path router advertisement (usually ignored/disabled on hosts) |
| Neighbor Solicitation / Advertisement | — (handled by ARP) | Type `135` / Type `136` | IPv6 L2 address resolution and DAD |
| Router Solicitation / Advertisement | — (handled by DHCP/static) | Type `133` / Type `134` | IPv6 SLAAC and default gateway discovery |

> [!CAUTION]
> Never apply a blanket `DROP` on ICMPv4 Type 3 Code 4 or ICMPv6 Type 2 (Packet Too Big). Doing so creates **PMTUD blackholes**: small packets (SYN, TLS ClientHello, SSH key exchange) succeed, while full-sized data segments hang indefinitely once the connection attempts to send MTU-sized frames over a tunnel or narrower link.

## Path MTU Discovery (PMTUD) and Blackhole Detection

When a host sends a packet with the **Don't Fragment (DF)** bit set in IPv4 (standard for TCP and modern QUIC) or any IPv6 packet (routers never fragment IPv6), a router whose egress link has a smaller MTU drops the packet and returns:

- **IPv4**: ICMP Type 3, Code 4 (*Fragmentation Needed and DF Set*) with the egress MTU in the low 16 bits of the 4-byte unused header field.
- **IPv6**: ICMPv6 Type 2, Code 0 (*Packet Too Big*) with the 32-bit MTU field.

The sending kernel caches the reduced MTU per destination in the route cache (`ip route get <dst>`) and shrinks subsequent TCP segments (or QUIC datagrams) to fit.

### Diagnosing a PMTUD Blackhole

Common triggers are WireGuard (`1420`), GRE/VXLAN (`1450`), PPPoE (`1492`), or AWS/GCP/Azure VPC peering tunnels where an intermediate firewall strips ICMP errors.

Test path MTU explicitly with `ping` using DF (`-M do`) and increasing payload sizes (remembering 20 bytes IPv4 + 8 bytes ICMP = 28 bytes overhead, or 40 + 8 = 48 bytes for IPv6):

```bash
# Test 1500-byte IPv4 frame (1472 payload + 28 header = 1500)
ping -M do -s 1472 -c 3 203.0.113.10

# Test 1420-byte WireGuard MTU (1392 payload + 28 header = 1420)
ping -M do -s 1392 -c 3 203.0.113.10

# IPv6 equivalent (1452 payload + 48 header = 1500)
ping -6 -M do -s 1452 -c 3 2001:db8::10
```

When a tunnel drops oversized packets without returning ICMP, `ping -M do -s 1472` times out with 100% packet loss while `ping -M do -s 1392` succeeds. Inspect the kernel's cached path MTU on Linux:

```bash
ip route get 203.0.113.10
# Look for "mtu 1420" and "expires ..." in the output
```

For TCP connections traversing broken firewalls, enable **PLPMTUD** (Packetization Layer Path MTU Discovery, RFC 4821 / RFC 8899) on Linux so TCP probes smaller MSS values without relying solely on ICMP:

```bash
# 0 = disabled, 1 = enabled on ICMP blackhole detection (recommended), 2 = always use probe_mtu
sudo sysctl -w net.ipv4.tcp_mtu_probing=1
```

## Traceroute and MTR Internals

`traceroute` and `mtr` map hop-by-hop forwarding by sending probes with incrementing TTL (IPv4) or Hop Limit (IPv6) values starting at `1`. Each router decrements TTL; when TTL reaches `0`, the router drops the probe and returns **ICMP Time Exceeded** from its ingress (or loopback) IP.

### Why Probe Protocol Matters

- **Classic UDP traceroute** (Linux `traceroute` default): Sends UDP datagrams to high ports (`33434+`). The final destination returns **ICMP Port Unreachable** (Type 3 Code 3). Firewalls often drop unsolicited UDP, causing `* * *` at the destination even when the host is reachable.
- **ICMP traceroute** (`traceroute -I`, `mtr` default): Sends ICMP Echo Requests. Better firewall traversal, though routers may rate-limit ICMP generation.
- **TCP traceroute** (`traceroute -T -p 443`, `mtr -T -P 443`): Sends TCP SYN packets to an open service port (`80`, `443`, `22`). The destination replies with `SYN-ACK` (then `RST` by the probe tool). This follows the exact ECMP hash and firewall path of real application traffic.

```bash
# TCP MTR to port 443 with AS lookup and no DNS delay
mtr -T -P 443 -n -z -c 20 203.0.113.10

# Paris-style / ECMP-aware traceroute using fixed flow tuple
traceroute -T -p 443 -n 203.0.113.10
```

### Reading `mtr` Output Without False Positives

A common mistake is blaming an intermediate hop that shows 40% packet loss while subsequent hops show 0% loss:

```text
Host                                      Loss%   Snt   Last   Avg  Best  Wrst StDev
1. 192.0.2.1                               0.0%    20    0.4   0.5   0.3   0.8   0.1
2. 198.51.100.14                          45.0%    20    3.2   3.4   2.9   4.1   0.3
3. 203.0.113.10                            0.0%    20   12.1  12.3  11.8  13.0   0.3
```

Hop 2 is **control-plane rate-limiting** ICMP Time Exceeded generation on its CPU while forwarding transit data-plane packets at 0% loss to Hop 3. Real packet loss persists from the failing hop all the way to the destination.

Similarly, sudden latency spikes at a single intermediate hop that disappear at the next hop indicate slow control-plane ICMP generation, not data-plane congestion.

## ICMP Rate Limiting and Kernel Protections

Linux rate-limits outbound ICMP error messages to prevent amplification and CPU exhaustion:

- `net.ipv4.icmp_ratelimit` (default `1000` ms? Wait—in Linux `icmp_ratelimit` is in milliseconds, default `1000` = 1 packet per 1000 ms per mask? Actually `icmp_ratelimit` is the minimum interval in ms, default `1000` on older kernels, `1000` jiffies/ms—let's be exact: `net.ipv4.icmp_ratelimit` is in milliseconds, default `1000` on many distros, and `net.ipv4.icmp_ratemask` is a bitmask of ICMP types subject to the limit).
- `net.ipv4.icmp_errors_use_inbound_ifaddr` (default `0`): When `1`, the router uses the IP address of the interface where the packet arrived as the source IP of the ICMP error, which simplifies debugging asymmetric paths.
- `net.ipv4.icmp_echo_ignore_broadcasts` (default `1`): Prevents Smurf amplification attacks by ignoring broadcast Echo Requests.

```bash
# Inspect current ICMP rate-limiting and error-source settings
sysctl net.ipv4.icmp_ratelimit net.ipv4.icmp_ratemask net.ipv4.icmp_errors_use_inbound_ifaddr net.ipv6.icmp.ratelimit
```

## ICMPv6 Diagnostic Essentials

In IPv6 networks, `ping` and `traceroute` require awareness of link-local scope (`fe80::/10`) and Neighbor Discovery:

```bash
# Ping a link-local address (interface zone ID is mandatory)
ping -6 fe80::1%eth0

# Trace IPv6 path using TCP port 443
traceroute -6 -T -p 443 -n 2001:db8::10
```

If `ping -6 fe80::1%eth0` fails while `ip -6 neigh show dev eth0` shows `FAILED`, the issue is Layer 2 / NDP (ICMPv6 Types 135/136), not routing. See [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md) for NDP troubleshooting and [Packets, Frames, and Encapsulation](03-packets-frames-encapsulation.md) for IP header TTL/Hop Limit and fragmentation fields.
