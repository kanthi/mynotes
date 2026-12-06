---
title: Host Forwarding and Routing Intro
---

# Host Forwarding and Routing Intro

Every IP host—whether a laptop, a container node, or a dedicated router—maintains a routing table and makes a forwarding decision for every outbound packet. On a standard endpoint (`ip_forward = 0`), the kernel routes only locally generated traffic and drops packets arriving for other destinations. Enabling forwarding (`ip_forward = 1`) turns the host into a router for transit packets, which requires explicit control over reverse-path filtering, policy routing, and firewall forwarding chains.

## Longest Prefix Match (LPM)

When the kernel looks up a destination IP in a routing table, it selects the route with the **longest matching prefix** (most specific subnet mask), regardless of the order in which routes were added:

```text
Destination: 10.20.30.45

Candidate routes in table main:
  0.0.0.0/0         via 192.168.1.1 dev eth0     (prefix length /0)
  10.20.0.0/16      via 10.20.0.1   dev eth1     (prefix length /16)
  10.20.30.0/24     dev eth2                     (prefix length /24)  <-- WINNER (on-link)
  10.20.30.45/32    via 10.99.0.1   dev wg0      (prefix length /32)  <-- WINNER if present
```

Tie-breakers when two routes have the **exact same prefix length**:
1. **Metric (administrative cost)**: Lower metric wins (`metric 100` beats `metric 200`).
2. **ECMP (Equal-Cost Multi-Path)**: If a single route has multiple `nexthop` entries with identical prefix and metric, the kernel hashes the packet's 5-tuple (or L3/L4 fields via `net.ipv4.fib_multipath_hash_policy`) across the next hops.

Query the kernel's exact forwarding decision for any destination—including source IP selection, egress interface, next-hop gateway, and cached MTU—without sending a packet:

```bash
# Ask the kernel how it would route to 1.1.1.1 (or from a specific source IP)
ip route get 1.1.1.1
ip route get 1.1.1.1 from 10.20.30.45 iif eth2
```

## Policy Routing with `ip rule` and Multiple Tables

Standard destination-only routing fails when a host has two uplinks (for example, a management NIC and a production NIC, or a physical uplink and a WireGuard tunnel) and must route replies out the same interface the request arrived on, or route specific VRFs/subnets differently.

Linux evaluates **Routing Policy Database (RPDB)** rules (`ip rule`) in ascending priority order before consulting a routing table:

```bash
ip rule show
```

Typical default RPDB:

```text
0:      from all lookup local
32766:  from all lookup main
32767:  from all lookup default
```

- `local` (table `255`): Local interface IPs, broadcast addresses, and loopback routes (kernel-managed).
- `main` (table `254`): Standard static, DHCP, and BGP/OSPF routes (`ip route show`).
- `default` (table `253`): Empty by default.

Add a source-based policy rule so traffic sourced from `198.51.100.10` always uses a dedicated uplink table (`100`) instead of `main`:

```bash
# Populate table 100 for the secondary uplink on eth1
sudo ip route add 198.51.100.0/24 dev eth1 src 198.51.100.10 table 100
sudo ip route add default via 198.51.100.1 dev eth1 table 100

# Direct packets sourced from 198.51.100.10 to table 100
sudo ip rule add from 198.51.100.10/32 table 100 priority 1000

# Verify the policy lookup
ip route get 8.8.8.8 from 198.51.100.10
```

## Enabling Host Forwarding (`ip_forward`)

A Linux host drops transit packets (packets whose destination IP is not in the `local` table) unless forwarding is enabled:

```bash
# Check current IPv4 and IPv6 forwarding state
sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding

# Enable persistently for a router, NAT gateway, or Kubernetes/Docker node
cat <<'EOF' | sudo tee /etc/sysctl.d/90-forwarding.conf
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
EOF
sudo sysctl --system
```

> [!IMPORTANT]
> Setting `net.ipv6.conf.all.forwarding = 1` changes IPv6 host behaviour: by default (`accept_ra = 1`), the kernel **stops accepting Router Advertisements (RAs)** on all interfaces once forwarding is enabled, which can silently drop an IPv6 default route learned via SLAAC. On dual-stack gateways that still learn an upstream default route via RA (such as residential/edge routers), set `net.ipv6.conf.<wan_iface>.accept_ra = 2`.

## Reverse Path Filtering (`rp_filter`) and Asymmetric Paths

Reverse Path Filtering (`net.ipv4.conf.<iface>.rp_filter`) is an anti-spoofing check that verifies whether the source IP of an incoming packet would be routed back out of the **same interface** it arrived on:

- `0`: Disabled. Required on interfaces receiving **asymmetric routes** (traffic arrives on `eth0`, replies leave via `eth1` or a tunnel).
- `1`: **Strict mode** (RFC 3704). Packet is dropped if the best route back to the source IP does not exit the ingress interface.
- `2`: **Loose mode**. Packet is accepted as long as the source IP is reachable via *any* interface in the routing table.

> [!CAUTION]
> Linux takes `max(conf.all.rp_filter, conf.<iface>.rp_filter)`. If `net.ipv4.conf.all.rp_filter = 1` is set (common in hardened distro defaults), setting `net.ipv4.conf.eth1.rp_filter = 0` has **no effect**—strict mode remains active. Always set `conf.all.rp_filter = 2` (or `0`) and tighten per-interface values where needed.

Check whether `rp_filter` is silently dropping packets:

```bash
# Enable logging of martian / rp_filter drops and inspect conntrack/IP stats
sudo sysctl -w net.ipv4.conf.all.log_martians=1
nstat -az IpExtInNoRoutes IpInAddrErrors
```

## Forwarding Path vs. Host Input Path (`nftables` / Netfilter)

When a packet arrives on a Linux host:
1. **Prerouting** (DNAT, conntrack) → **Routing Decision**.
2. If destination IP is local (`table local`) → **Input** hook → local socket.
3. If destination IP is remote and `ip_forward = 1` → **Forward** hook → **Postrouting** (SNAT/MASQUERADE) → egress interface.

If Docker, Kubernetes (`kube-proxy`), or `ufw`/`firewalld` sets the `FORWARD` chain policy to `DROP`, enabling `ip_forward = 1` alone is not enough—transit traffic will still be dropped at the `FORWARD` hook until explicitly allowed in `nftables` (or `iptables`).

## Failure Modes Summary

| Symptom | Root Cause | Diagnostic Command | Fix |
| --- | --- | --- | --- |
| Transit packets dropped despite valid routes | `ip_forward = 0` or `nftables` `forward` policy `drop` | `sysctl net.ipv4.ip_forward` + `sudo nft list ruleset` | Enable `ip_forward = 1` and allow forwarded flow |
| Asymmetric / multi-homed ingress packets silently dropped | Strict `rp_filter = 1` (`max(all, iface)`) | `sysctl -a \| grep rp_filter` + `log_martians=1` | Set `conf.all.rp_filter = 2` (or `0`) |
| IPv6 default route disappears after enabling forwarding | `forwarding=1` disables `accept_ra=1` | `ip -6 route show default` | Set `accept_ra = 2` on WAN interface |
| Replies exit wrong NIC on dual-homed server | Missing RPDB `ip rule` for secondary source IP | `ip route get <client> from <sec_ip>` | Add `ip rule` + per-uplink routing table |

See [Linux Neighbour Tables in Production: Timers, Table Limits and ARP Flux](07b-neighbour-tables-timers-limits-arp-flux.md) for how the egress interface resolves the next-hop MAC after routing selects the gateway, and [Control, Data, and Management Planes](12-control-data-management-planes.md) for how routing daemons populate the kernel FIB.
