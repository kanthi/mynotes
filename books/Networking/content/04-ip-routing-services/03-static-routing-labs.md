---
title: Static Routing Labs
---

# Static Routing Labs

Static routing gives exact, deterministic control over every forwarding decision in a topology. Building a multi-router lab with Linux network namespaces (`ip netns`) lets you observe Longest Prefix Match, floating static failover, asymmetric paths, and forwarding loops directly with kernel tools—without hypervisor overhead.

## Three-Router Triangle Topology

The lab builds three routers (`r1`, `r2`, `r3`) connected in a triangle of `/31` point-to-point transit links (RFC 3021), each with a `/32` loopback address, plus two optional edge hosts (`h1` and `h2`) representing attached LANs.

![Three-router triangle topology showing r1 with loopback 1.1.1.1/32, r2 with loopback 2.2.2.2/32, and r3 with loopback 3.3.3.3/32 interconnected by r1-r2, r1-r3, and r2-r3 point-to-point links, with optional LAN hosts h1 and h2](../../images/diagram-lab-triangle.svg)

| Link | Left Side | Right Side | Purpose |
| :--- | :--- | :--- | :--- |
| `r1-r2` | `r1`: `10.0.12.0/31` | `r2`: `10.0.12.1/31` | Transit link |
| `r1-r3` | `r1`: `10.0.13.0/31` | `r3`: `10.0.13.1/31` | Transit link |
| `r2-r3` | `r2`: `10.0.23.0/31` | `r3`: `10.0.23.1/31` | Direct transit link |
| `h1-r2` | `h1`: `10.2.0.10/24` | `r2`: `10.2.0.1/24` | LAN 2 |
| `h2-r3` | `h2`: `10.3.0.10/24` | `r3`: `10.3.0.1/24` | LAN 3 |

## Building the Lab with Linux Namespaces

Save and run this script as root (or with `sudo`) to create the five namespaces, wire the `veth` pairs, enable IP forwarding, and assign addresses:

```bash
#!/usr/bin/env bash
set -euo pipefail

for ns in r1 r2 r3 h1 h2; do
  ip netns del "$ns" 2>/dev/null || true
  ip netns add "$ns"
  ip -n "$ns" link set lo up
done

# Enable IPv4 forwarding on routers only
for r in r1 r2 r3; do
  ip netns exec "$r" sysctl -qw net.ipv4.ip_forward=1
done

# Loopbacks
ip -n r1 addr add 1.1.1.1/32 dev lo
ip -n r2 addr add 2.2.2.2/32 dev lo
ip -n r3 addr add 3.3.3.3/32 dev lo

connect() {
  local ns1=$1 if1=$2 ip1=$3 ns2=$4 if2=$5 ip2=$6
  ip link add "$if1" netns "$ns1" type veth peer name "$if2" netns "$ns2"
  ip -n "$ns1" addr add "$ip1" dev "$if1"
  ip -n "$ns2" addr add "$ip2" dev "$if2"
  ip -n "$ns1" link set "$if1" up
  ip -n "$ns2" link set "$if2" up
}

# Triangle point-to-point links
connect r1 eth12 10.0.12.0/31 r2 eth21 10.0.12.1/31
connect r1 eth13 10.0.13.0/31 r3 eth31 10.0.13.1/31
connect r2 eth23 10.0.23.0/31 r3 eth32 10.0.23.1/31

# Optional LANs
connect h1 eth0 10.2.0.10/24 r2 eth2h 10.2.0.1/24
connect h2 eth0 10.3.0.10/24 r3 eth3h 10.3.0.1/24

# Default gateways on edge hosts
ip -n h1 route add default via 10.2.0.1
ip -n h2 route add default via 10.3.0.1
```

> [!NOTE]
> `/31` addressing (RFC 3021) eliminates wasted network and broadcast addresses on point-to-point links. Linux kernels support `/31` natively without special flags.

## Baseline Reachability and Floating Static Routes

Without static routes on `r1`, `r2`, and `r3`, each router only knows its directly connected subnets. Configure primary paths along the direct `r2-r3` link and floating backup routes via `r1` using a higher kernel `metric`:

```bash
# On r2: prefer direct link to r3 (metric 10), backup via r1 (metric 100)
ip -n r2 route add 3.3.3.3/32 via 10.0.23.1 dev eth23 metric 10
ip -n r2 route add 3.3.3.3/32 via 10.0.12.0 dev eth21 metric 100
ip -n r2 route add 10.3.0.0/24 via 10.0.23.1 dev eth23 metric 10
ip -n r2 route add 10.3.0.0/24 via 10.0.12.0 dev eth21 metric 100
ip -n r2 route add 1.1.1.1/32 via 10.0.12.0 dev eth21

# On r3: prefer direct link to r2 (metric 10), backup via r1 (metric 100)
ip -n r3 route add 2.2.2.2/32 via 10.0.23.0 dev eth32 metric 10
ip -n r3 route add 2.2.2.2/32 via 10.0.13.0 dev eth31 metric 100
ip -n r3 route add 10.2.0.0/24 via 10.0.23.0 dev eth32 metric 10
ip -n r3 route add 10.2.0.0/24 via 10.0.13.0 dev eth31 metric 100
ip -n r3 route add 1.1.1.1/32 via 10.0.13.0 dev eth31

# On r1: transit routes between r2 and r3
ip -n r1 route add 2.2.2.2/32 via 10.0.12.1 dev eth12
ip -n r1 route add 10.2.0.0/24 via 10.0.12.1 dev eth12
ip -n r1 route add 3.3.3.3/32 via 10.0.13.1 dev eth13
ip -n r1 route add 10.3.0.0/24 via 10.0.13.1 dev eth13
```

Test reachability from `h1` to `h2` and from `r2` to `r3`'s loopback:

```bash
ip netns exec h1 ping -c 3 10.3.0.10
ip netns exec r2 ping -I 2.2.2.2 -c 3 3.3.3.3
```

### Testing Failover

Bring down the direct link on `r2` and verify that traffic immediately shifts to the `metric 100` path through `r1`:

```bash
ip -n r2 link set eth23 down
ip netns exec r2 route get 3.3.3.3
# 3.3.3.3 from 10.0.12.1 via 10.0.12.0 dev eth21 uid 0
ip netns exec h1 traceroute -n 10.3.0.10
```

Restore the link with `ip -n r2 link set eth23 up` before proceeding.

## Observing Asymmetric Routing

Suppose an operator leaves `r2 -> r3` on the direct `eth23` link, but changes `r3 -> r2` to prefer `r1`:

```bash
ip -n r3 route replace 10.2.0.0/24 via 10.0.13.0 dev eth31 metric 5
```

Run `tcpdump` on `r1` while pinging from `h1` to `h2`:

```bash
ip netns exec r1 tcpdump -ni any icmp
```

In another terminal, run `ip netns exec h1 ping -c 2 10.3.0.10`. On `r1`, you will see **only** `ICMP echo reply` packets (`10.3.0.10 > 10.2.0.10`); the `ICMP echo request` packets travel directly from `r2` to `r3` over `eth23` and never touch `r1`.

## Failure-Mode Labs

### 1. Unidirectional Routing (Missing Return Route)

Delete `r3`'s route to `10.2.0.0/24` (after removing the `metric 5` override):

```bash
ip -n r3 route del 10.2.0.0/24 via 10.0.13.0
ip -n r3 route del 10.2.0.0/24 via 10.0.23.0
ip -n r3 route del 10.2.0.0/24 via 10.0.13.0 metric 100 2>/dev/null || true
```

When `h1` pings `10.3.0.10`, `h2` receives the `ICMP echo request` and transmits an `ICMP echo reply` to its default gateway `r3`. Because `r3` has no route for `10.2.0.0/24`, `r3` drops the packet and sends `ICMP Net Unreachable` back to `h2`, while `h1` times out silently.

### 2. Forwarding Loop via Mismatched Static Routes

If `r1` points `10.99.0.0/24` to `r2`, and `r2` points `10.99.0.0/24` back to `r1`:

```bash
ip -n r1 route add 10.99.0.0/24 via 10.0.12.1
ip -n r2 route add 10.99.0.0/24 via 10.0.12.0
```

A single `ping -c 1 10.99.0.1` from `r1` bounces between `r1` and `r2` 64 times until TTL hits 0, producing `Time to live exceeded` and a burst of 64 packets on `eth12`.

### 3. The `linkdown` vs. `onlink` Trap

In a virtualized or switched topology, `r2` might be separated from `r3` by an L2 switch. If `r3` loses power or its interface goes down, `r2`'s interface toward the switch stays `UP` (`NO-CARRIER` is not raised). Static routes on `r2` pointing `via 10.0.23.1` remain installed in the FIB even though `10.0.23.1` is unreachable, blackholing traffic instead of failing over to `metric 100`. In production, pair static routes with Bidirectional Forwarding Detection (BFD) or dynamic routing protocols rather than relying on physical link-down events.

## Cleanup

```bash
for ns in r1 r2 r3 h1 h2; do
  ip netns del "$ns" 2>/dev/null || true
done
```
