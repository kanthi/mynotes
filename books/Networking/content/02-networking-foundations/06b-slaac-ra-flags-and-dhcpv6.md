---
title: 'SLAAC, the RA M/O Flags and DHCPv6: What a Linux Host Actually Does'
---

# SLAAC, the RA M/O Flags and DHCPv6: What a Linux Host Actually Does

IPv6 host configuration splits responsibilities across two protocols—ICMPv6 **Router Advertisements (RA)** and **DHCPv6**—and across two layers on a Linux host: the **kernel** and **userspace**. Misunderstanding which component owns which flag is the primary cause of silent IPv6 outages.

## Who Consumes Each Part of a Router Advertisement

When a Linux interface comes up, it sends a **Router Solicitation (RS, ICMPv6 Type 133)** to the all-routers link-local multicast address `ff02::2`. Routers reply with a **Router Advertisement (RA, ICMPv6 Type 134)** sent to `ff02::1` (or unicast to the host's link-local address).

![Who consumes each part of a Router Advertisement on a Linux host.](../../images/diagram-slaac-ra.svg)

Crucially, **DHCPv6 has no default-gateway option**. Regardless of whether you run SLAAC, stateless DHCPv6, or stateful DHCPv6, the default route *always* comes from the RA's **Router Lifetime** field (and the router's link-local source address).

## Kernel vs. Userspace Ownership on Linux

Depending on your network manager, RA processing is either handled directly by the kernel (`net/ipv6/ndisc.c` and `addrconf.c`) or delegated to userspace:

| RA Field / Option | Kernel (`accept_ra=1`) | `systemd-networkd` / `NetworkManager` |
|---|---|---|
| **Router Lifetime** (> 0) | Installs `default via fe80::...` in kernel FIB | Sets `accept_ra=0` in kernel; parses RA in userspace and installs default route |
| **PIO (Type 3, `A=1`, `L=1`)** | Adds on-link `/64` route and auto-generates SLAAC address | Computes RFC 7217 / privacy address in userspace and adds via Netlink |
| **RIO (Type 24, RFC 4191)** | Installs more-specific routes if `accept_ra_rtr_pref` / `accept_ra_rt_info_max_plen` allow | Parses RIO and installs routes via Netlink |
| **RDNSS / DNSSL (Types 25, 31)** | **Ignored by kernel** (emits Netlink `RTM_NEWNDUSEROPT` event) | Consumed by `systemd-resolved`, `rdnssd`, or `NetworkManager` |
| **M and O Flags** | **Ignored by kernel** (triggers Netlink notification only) | Triggers userspace DHCPv6 client (`systemd-networkd` built-in, `dhclient -6`, `dhcpcd`) |

> [!IMPORTANT]
> The Linux kernel **never** starts a DHCPv6 client and **never** configures DNS servers from an RA. It only reads the `M` and `O` flags to forward them to userspace via Netlink. If no userspace daemon is listening for RAs or running DHCPv6, `M=1` and `RDNSS` options have zero effect.

## The Four `(M, O)` Flag Combinations

An RA header contains two single-bit flags—`M` (**Managed Address Configuration**) and `O` (**Other Configuration**)—while each Prefix Information Option (PIO, Option 3) carries `A` (**Autonomous Address Configuration**) and `L` (**On-Link**):

| `M` | `O` | `A` (in PIO) | Standard Mode | What a Configured Linux Host Does |
|---|---|---|---|---|
| `0` | `0` | `1` | **SLAAC only** | Generates `/64` address(es) from PIO, installs default route from RA, takes DNS from RA `RDNSS` (RFC 8106). No DHCPv6 packets sent. |
| `0` | `1` | `1` | **SLAAC + Stateless DHCPv6** | Generates `/64` address(es) from PIO and default route from RA; sends DHCPv6 `Information-Request` (not `Solicit`) for DNS/NTP/search domains. |
| `1` | `0` or `1` | `0` | **Stateful DHCPv6 only** | Installs default route from RA; runs full 4-message DHCPv6 (`Solicit`/`Advertise`/`Request`/`Reply`) for `IA_NA` (`/128` address) and DNS. |
| `1` | `1` | `1` | **Dual SLAAC + Stateful DHCPv6** | Host configures *both* a SLAAC `/64` address and a DHCPv6 `IA_NA` `/128` address, plus default route from RA. Common in enterprise/cloud transition networks. |

> [!NOTE]
> Per RFC 4861, when `M=1`, the `O` flag is redundant because stateful DHCPv6 `Reply` messages already deliver all "other" configuration options (DNS, NTP, domain search).

## The `forwarding=1` Trap and `accept_ra`

The single most common Linux IPv6 failure happens on routers, Kubernetes nodes, and WireGuard/Docker hosts when IPv6 forwarding is enabled:

```bash
sysctl net.ipv6.conf.eth0.forwarding
sysctl net.ipv6.conf.eth0.accept_ra
```

By Linux kernel design, enabling `net.ipv6.conf.<iface>.forwarding=1` (or `all.forwarding=1`) causes `accept_ra=1` to **stop accepting Router Advertisements**, because routers are not supposed to auto-configure themselves from other routers' RAs. On a host that must both forward container/VM traffic *and* learn its own uplink via SLAAC, set `accept_ra=2`:

```bash
# Accept RAs even when IPv6 forwarding is enabled on the interface
sudo sysctl -w net.ipv6.conf.eth0.accept_ra=2
```

If `systemd-networkd` manages `eth0`, it bypasses the kernel RA parser (`accept_ra=0`) and handles RAs in userspace—configure `IPv6AcceptRA=yes` explicitly in the `.network` unit so forwarding does not break uplink SLAAC.

## Duplicate Address Detection (DAD) and Prefix Delegation

Before any newly formed IPv6 address (SLAAC, DHCPv6, or static) becomes usable, Linux runs **Duplicate Address Detection (DAD)**:
1. The address enters the `tentative` state.
2. The kernel joins the solicited-node multicast group (`ff02::1:ffXX:XXXX`) and sends a Neighbor Solicitation (NS) from `::` targeting the new address.
3. If no Neighbor Advertisement (NA) arrives within `dad_transmits` × `RetransTimer` (default ~1 second), the address transitions to `preferred`.
4. If a peer responds, the address is marked `dadfailed` and cannot be used.

For downstream routing (home/branch CPEs, bare-metal hypervisors, or multi-tenant gateways), **DHCPv6 Prefix Delegation (`IA_PD`, RFC 8415)** delegates an entire `/56` or `/48` block to the requesting router rather than a single `/128` `IA_NA` address, allowing the router to carve `/64` subnets for internal VLANs and advertise them via its own RAs.

## Inspecting and Debugging RA + DHCPv6 on Linux

```bash
# Capture live Router Solicitations, Router Advertisements, and DHCPv6 (UDP 546/547)
sudo tcpdump -i eth0 -n -vv 'icmp6 and (ip6[40] == 133 or ip6[40] == 134) or (udp port 546 or udp port 547)'

# Probe the local router's RA flags, PIOs, and RDNSS directly (from ndisc6 package)
rdisc6 eth0

# Check if an address is stuck in tentative or dadfailed state
ip -6 addr show dev eth0
```

| Symptom | Root Cause | Diagnostic Evidence |
|---|---|---|
| Host has `fe80::` only, no default route | `forwarding=1` with `accept_ra=1`, or firewall drops `ff02::1` / ICMPv6 Type 134 | `rdisc6 eth0` sees RA, but `ip -6 route` has no `default` |
| Host has GUA from SLAAC, DNS fails | Router omits `RDNSS` (Type 25) and `O=0`, or `rdnssd`/resolved not running | `rdisc6 eth0` shows no `Recursive DNS server` option |
| `M=1` set, host gets default route but no IP | DHCPv6 server unreachable, or UDP port 546 (client) blocked by host firewall | `tcpdump` shows DHCPv6 `Solicit` with no `Advertise` reply |
| `ip -6 addr` shows `dadfailed` | L2 loop reflecting host's own NS back, or genuine address collision | `tcpdump` shows NA for host's tentative IP arriving from own/peer MAC |

Next: [IPv6 Extension Headers and Fragmentation](06c-ipv6-extension-headers-and-fragmentation.md) and [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md).
