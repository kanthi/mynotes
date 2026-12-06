---
title: ARP, ND, and Local Resolution
---

# ARP, ND, and Local Resolution

Before a host can transmit an IP packet over Ethernet, it must resolve the **next-hop IP address** (either an on-link peer or the default gateway) to a **48-bit MAC address**. IPv4 uses **ARP (Address Resolution Protocol, RFC 826)**; IPv6 replaces ARP with **Neighbor Discovery (ND, RFC 4861)** running over ICMPv6.

## ARP (IPv4) vs. Neighbor Discovery (IPv6)

| Property | IPv4 ARP | IPv6 Neighbor Discovery (ND) |
|---|---|---|
| **Transport / EtherType** | Standalone L2 protocol (`0x0806`) | ICMPv6 (`Next Header = 58`) over IPv6 (`0x86DD`) |
| **Resolution Request** | ARP Request to L2 broadcast `ff:ff:ff:ff:ff:ff` | Neighbor Solicitation (NS, Type 135) to **Solicited-Node Multicast** `ff02::1:ffXX:XXXX` |
| **Resolution Reply** | ARP Reply (unicast to requester MAC) | Neighbor Advertisement (NA, Type 136) with `Solicited` + `Override` flags |
| **Reachability Verification** | Re-ARP after timeout; no explicit L3 ACK | **NUD (Neighbor Unreachability Detection)**: probes `STALE` → `DELAY` → `PROBE` using unicast NS |
| **L2 Multicast Noise** | Wakes every NIC in the VLAN/broadcast domain | Hardware NIC multicast filter drops NS for other hosts' last 24 bits |
| **Duplicate Detection** | ACD / Gratuitous ARP (RFC 5227) | Built-in DAD (NS from `::`) before address becomes `preferred` |

In IPv6, a host with address `2001:db8::1234:5678` automatically joins the solicited-node multicast group `ff02::1:ff34:5678` (taking the last 24 bits of its unicast IPv6 address), mapped to Ethernet multicast MAC `33:33:ff:34:56:78`. Only NICs whose last 24 IPv6 bits match `34:56:78` process the Neighbor Solicitation.

## The Linux Neighbor State Machine

Both IPv4 ARP and IPv6 ND share the same kernel neighbor subsystem (`ip neigh`). Every entry transitions through a well-defined state machine:

```text
  [NOARP / NONE]
        │ (packet to resolve)
        ▼
   INCOMPLETE ────(timeout / no reply)────► FAILED
        │
        │ (ARP reply / NA received)
        ▼
    REACHABLE ────(BaseReachableTime expires)────► STALE
        ▲                                            │
        │ (solicited NA / ARP / upper-layer ACK)     │ (outbound packet sent)
        └─────────────────── PROBE ◄────(5s)──── DELAY
```

- **`REACHABLE`**: Confirmed recently; valid for `base_reachable_time_ms` (default 30 s, randomized 0.5×–1.5×).
- **`STALE`**: Reachability timer expired, but the MAC is still used immediately if traffic flows—avoiding resolution latency—while transitioning to `DELAY`.
- **`DELAY`**: Waits 5 seconds (`delay_first_probe_time`) for upper-layer confirmation (e.g., TCP ACK via `MSG_CONFIRM`). If none arrives, moves to `PROBE`.
- **`PROBE`**: Sends unicast ARP/NS probes (`ucast_solicit`, default 3 attempts) directly to the cached MAC. Fails to `FAILED` if unanswered.
- **`PERMANENT`**: Static entry (`ip neigh add ... nud permanent`), never expires or probes.

## Inspecting and Manipulating the Neighbor Table

```bash
# Show IPv4 and IPv6 neighbor entries with states and reference counts
ip neigh show
ip -6 neigh show dev eth0

# Watch neighbor state transitions in real time (useful during failover/GARP tests)
ip monitor neigh

# Trigger a manual ARP/ND probe or flush stale entries
arping -I eth0 -c 3 10.20.0.1
sudo ip neigh flush dev eth0
```

```text
10.20.0.1 dev eth0 lladdr 00:1c:73:00:00:01 REACHABLE
10.20.0.55 dev eth0 INCOMPLETE
fe80::1 dev eth0 lladdr 00:1c:73:00:00:01 router STALE
```

Notice the `router` flag on `fe80::1`: IPv6 ND tracks whether a neighbor is a router (`IsRouter` bit in NA) so the host detects immediately if a gateway demotes itself.

## Gratuitous ARP, Unsolicited NA, and Failover

When a high-availability VIP (VRRP, Keepalived, MetalLB) moves from Node A to Node B, peers still hold Node A's MAC in their `REACHABLE` cache:
- **IPv4**: Node B sends a **Gratuitous ARP (GARP)**—an ARP Request or Reply where Sender IP = Target IP = VIP—to `ff:ff:ff:ff:ff:ff`, updating switch FDBs and peer ARP caches.
- **IPv6**: Node B sends an **unsolicited Neighbor Advertisement** to `ff02::1` with `Router` (if router) and `Override=1, Solicited=0`.

> [!NOTE]
> By default (`arp_accept=0`), Linux updates *existing* ARP cache entries when it receives a Gratuitous ARP, but ignores GARP for IPs not yet in its neighbor table. Set `net.ipv4.conf.<iface>.arp_accept=1` if you want hosts to create new ARP entries from unsolicited GARP frames.

## Common Resolution Failure Modes

| Symptom | Root Cause | Diagnostic Check |
|---|---|---|
| Entry stuck in `INCOMPLETE` or `FAILED` | Host down, wrong VLAN, firewall blocking ARP/ICMPv6 NS, or L2 isolation (PVLAN) | `tcpdump -i eth0 -n 'arp or icmp6'` shows requests leaving with zero replies |
| Traffic blackholes after VIP failover | Peer ignores GARP/unsolicited NA, or switch port-security blocks MAC move | `ip monitor neigh` on client; verify `Override=1` on NA or GARP on wire |
| Neighbor cache thrashing / `Neighbor table overflow` | Large `/16` L2 domain or scan exhausting `gc_thresh3` (default 1024) | Raise `net.ipv4.neigh.default.gc_thresh{1,2,3}` (and `ipv6`); shrink L2 domain |
| Wrong MAC returned for an IP | **ARP flux** on multi-homed Linux host or **ARP spoofing** / duplicate IP | Compare `lladdr` in `ip neigh` against known NIC MACs; enable `arp_ignore=1` + `arp_announce=2` |

> [!CAUTION]
> In Linux kernel networking, `gc_thresh3` defaults to `1024` entries. On busy bare-metal routers or Kubernetes nodes with > 1000 L2 neighbors, `ip neigh` overflows silently drop new resolutions with `Neighbor table overflow` in `dmesg`. Tune `gc_thresh1=1024`, `gc_thresh2=4096`, `gc_thresh3=8192` on large L2 segments.

Further reading: [Neighbour Tables, Timers, Limits & ARP Flux](07b-neighbour-tables-timers-limits-arp-flux.md) and [IPv4 Address Conflict Detection](07c-ipv4-address-conflict-detection.md).
