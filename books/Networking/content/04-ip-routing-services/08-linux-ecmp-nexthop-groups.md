---
title: 'Linux ECMP: Nexthop Objects, Hash Policies and Resilient Groups'
---

# Linux ECMP: Nexthop Objects, Hash Policies and Resilient Groups

Equal-Cost Multi-Path (ECMP) routing distributes traffic across multiple next-hops that share the same prefix and metric. In leaf-spine data centers, Anycast edge POPs, and multi-link BGP fabrics, how the kernel hashes flows onto paths—and how it updates those paths during link churn—determines whether TCP streams stay ordered and balanced.

## Flow Hashing vs. Per-Packet Load Balancing

Linux never performs round-robin per-packet ECMP by default because sending consecutive packets of the same TCP connection over links with slightly different latencies causes out-of-order delivery, triggering spurious duplicate ACKs and congestion-window collapse. Instead, the kernel computes a deterministic hash over packet header fields so all packets of a given flow follow the same next-hop.

### Kernel Multipath Hash Policies

Linux controls which header fields feed the ECMP hash via `net.ipv4.fib_multipath_hash_policy` (and `net.ipv6.fib_multipath_hash_policy`):

| Value | Policy | Hash Inputs |
| :--- | :--- | :--- |
| `0` (default) | Layer 3 | Source IP, Destination IP (IPv6 adds Flow Label) |
| `1` | Layer 4 (5-tuple) | Src IP, Dst IP, IP Protocol, Src Port, Dst Port |
| `2` | Layer 3 or inner L3 | Inner L3 fields for encapsulated packets (GRE, VXLAN, IPIP) |
| `3` | Custom bitmask (5.12+) | Controlled by `net.ipv4.fib_multipath_hash_fields` |

In production, `0` (L3-only) fails to balance traffic between two high-bandwidth hosts (such as a proxy talking to an upstream database over 64 parallel TCP sockets) because every socket shares the same source and destination IP. Set `fib_multipath_hash_policy=1` on Linux routers and Anycast nodes:

```bash
sudo sysctl -w net.ipv4.fib_multipath_hash_policy=1
sudo sysctl -w net.ipv6.fib_multipath_hash_policy=1
sudo sysctl -w net.ipv4.fib_multipath_use_neigh=1
```

> [!TIP]
> Enabling `net.ipv4.fib_multipath_use_neigh=1` tells the kernel to skip an ECMP next-hop whose ARP/ND entry is in the `FAILED` state, preventing blackholing when a peer router dies while the intermediate L2 switch keeps the physical link up.

## Legacy Inline ECMP vs. Nexthop Objects (`ip nexthop`)

Historically, ECMP routes embedded next-hops inline on every prefix:

```bash
# Legacy inline ECMP route
ip route add 10.50.0.0/16 \
  nexthop via 192.0.2.1 dev eth0 weight 1 \
  nexthop via 192.0.2.5 dev eth1 weight 1
```

At BGP scale (hundreds of thousands of prefixes sharing the same 4 spine uplinks), inline routes force the control plane (FRR/BIRD) to rewrite every single route in the kernel whenever one spine link flaps.

Kernel 5.3+ introduced standalone **Nexthop Objects** (`ip nexthop`). Prefixes reference a single `nhid`, and a nexthop group bundles multiple nexthop IDs:

```bash
# Create individual nexthop objects
ip nexthop add id 1 via 192.0.2.1 dev eth0
ip nexthop add id 2 via 192.0.2.5 dev eth1

# Bundle them into a weighted ECMP group
ip nexthop add id 100 group 1/2

# Attach 100,000 prefixes to nhid 100
ip route add 10.50.0.0/16 nhid 100
```

When `eth1` fails or its weight changes, FRR updates `id 100` in one netlink operation (`ip nexthop replace id 100 group 1`) and every prefix pointing to `nhid 100` converges instantaneously.

## Resilient Nexthop Groups (Consistent Hashing)

Standard modulo-N ECMP (`hash(flow) % N`) remaps nearly every active flow whenever `N` changes (e.g., adding or removing a 4th backend in a 3-node group shifts ~75% of flows). For stateful load balancers and L4 Anycast VIPs (such as Maglev/Katran or BGP ECMP toward NAT/firewall appliances), breaking existing connections during scaling is unacceptable.

Kernel 5.13+ added **Resilient Nexthop Groups** (`type resilient`), which replace modulo-N selection with a fixed-size hash-bucket lookup table:

```bash
ip nexthop add id 200 group 1/2/3 type resilient \
  buckets 128 idle_timer 120 unbalanced_timer 600
```

| Parameter | Meaning |
| :--- | :--- |
| `buckets 128` | Fixed hash table size (power of 2). Flows map to `hash % 128`. |
| `idle_timer 120` | Seconds a bucket must be idle before it can be reassigned to rebalance weights. |
| `unbalanced_timer 600` | Maximum seconds a group may stay unbalanced before busy buckets are migrated. |

When a member is removed from a resilient group, only the buckets owned by that failed member are reassigned to surviving members; all other active flows remain pinned to their original next-hop. When a new member joins, the kernel migrates idle buckets first, avoiding disruption to live TCP/QUIC connections.

Inspect the live bucket-to-nexthop mapping and idle timers:

```bash
ip nexthop bucket show id 200
```

## Verifying ECMP Distribution in a Namespace Lab

Test 5-tuple hashing and `ip nexthop` behavior locally with `ip route get` using varying destination ports (`dport`):

```bash
# Verify hash policy 1 routes different L4 ports across different nexthops
ip route get 10.50.0.10 from 198.51.100.1 ipproto tcp sport 40001 dport 443
ip route get 10.50.0.10 from 198.51.100.1 ipproto tcp sport 40002 dport 443
```

With `fib_multipath_hash_policy=1`, varying `sport` distributes the queries across `id 1` and `id 2`. With `fib_multipath_hash_policy=0`, both queries resolve to the exact same next-hop because the source and destination IPs are identical.

## Production Failure Modes

- **ECMP Polarization in Clos Fabrics:** If two tiers of routers (e.g., leaf and spine) use the exact same hash algorithm and seed over the same 5-tuple, flows arriving on spine-1's odd port subset may all hash to the same subset of downstream links at the next tier, leaving half the fabric links underutilized. Modern NOSes and Linux (`fib_multipath_hash_seed` / per-node hash seeds) mitigate polarization by seeding the hash differently per tier.
- **IPv4/IPv6 Policy Drift:** Enabling `net.ipv4.fib_multipath_hash_policy=1` without setting `net.ipv6.fib_multipath_hash_policy=1` leaves IPv6 traffic on L3-only hashing, causing single-peer-pair saturation on dual-stack fabrics.
- **Ignoring Hardware Offload Limits:** Software Linux supports arbitrary `buckets` sizes, but hardware switch ASICs (using `switchdev` / SONiC) enforce fixed hardware ECMP table sizes and power-of-two bucket limits. Always check `ip -d nexthop show` for `offload` flags on ASIC-backed routers.
