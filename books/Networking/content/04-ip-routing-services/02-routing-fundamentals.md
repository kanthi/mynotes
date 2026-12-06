---
title: Routing Fundamentals
---

# Routing Fundamentals

IP routing separates the control plane that builds reachability tables from the data plane that forwards individual packets. When a packet arrives at an interface, the forwarding engine does not run a routing protocol or inspect topology graphs; it performs a deterministic lookup in the Forwarding Information Base (FIB) using the packet's destination IP address, decrements the Time-to-Live (TTL) or Hop Limit, rewrites the Layer 2 header, and transmits the frame toward the resolved next hop.

## Control Plane vs. Data Plane (RIB and FIB)

Network operating systems and Linux routers maintain two distinct views of reachability:

- **Routing Information Base (RIB):** The control-plane table maintained by routing daemons (such as FRRouting, BIRD, or GoBGP) and static configuration. The RIB stores every candidate route learned from connected interfaces, static entries, OSPF, IS-IS, and BGP, along with protocol-specific attributes such as administrative distance, metric, and AS path.
- **Forwarding Information Base (FIB):** The optimized data-plane table programmed into the Linux kernel (`fib_trie` for IPv4, radix tree for IPv6) or hardware ASIC TCAM/SRAM. Only the single best active route (or ECMP group) per prefix enters the FIB.

```text
  [ OSPF ]   [ BGP ]   [ Static ]
      \         |         /
       v        v        v
  +---------------------------+
  |   RIB (Control Plane)     |  <-- Best-path selection (AD, metric, policy)
  +---------------------------+
                |
        installs active routes
                v
  +---------------------------+
  |   FIB (Kernel / ASIC)     |  <-- Fast Longest Prefix Match (LPM)
  +---------------------------+
                |
        resolves L2 adjacency
                v
  [ ARP / ND Neighbour Table ] ---> Egress Frame
```

On Linux, `ip route show` reads the kernel FIB directly. When a routing daemon like FRR runs on the host, `vtysh -c "show ip route"` displays the daemon's RIB, while `ip route show proto bgp` confirms which routes were successfully installed into the kernel FIB.

## Longest Prefix Match (LPM)

Every FIB lookup obeys Longest Prefix Match: among all routes whose network prefix contains the destination IP address, the router selects the route with the longest subnet mask (highest prefix length). Prefix length always overrides administrative distance, protocol preference, and metric.

Consider a router with these routes in its FIB:

| Prefix | Next Hop / Interface | Reason |
| :--- | :--- | :--- |
| `0.0.0.0/0` | `via 192.0.2.1 dev eth0` | Default route |
| `10.20.0.0/16` | `via 198.51.100.2 dev eth1` | Aggregate corporate prefix |
| `10.20.4.0/24` | `via 198.51.100.6 dev eth2` | Specific site subnet |
| `10.20.4.12/32` | `blackhole` | Host null-route |

A packet destined for `10.20.4.12` matches all four entries, but the `/32` host route wins because 32 bits match. A packet for `10.20.4.99` matches `/0`, `/16`, and `/24`, so it exits `eth2` toward `198.51.100.6`.

### Linux Routing Tables (`local` vs. `main`)

Linux organizes the FIB into numbered tables. Before checking `main` (table 254), the kernel queries `local` (table 255), which holds the host's own IP addresses, broadcast addresses, and subnet routes for local delivery:

```bash
ip -br addr show
ip route show table local
ip route show table main
```

To verify the exact forwarding decision the kernel makes for a specific destination without sending traffic, use `ip route get`:

```bash
ip route get 10.20.4.99
# 10.20.4.99 via 198.51.100.6 dev eth2 src 198.51.100.5 uid 0
#     cache
```

For low-level debugging of the kernel's compressed prefix tree, `/proc/net/fib_trie` exposes the exact trie nodes, prefix lengths, and route scopes (`HOST`, `LINK`, `UNIVERSE`).

## Next-Hop Resolution and Recursive Lookups

A route entry specifies either a directly attached egress interface (connected route) or a next-hop IP address (`via <ip>`). The router never puts a next-hop IP into the Ethernet header; it uses the next-hop IP to look up a Layer 2 MAC address in the neighbour table (ARP for IPv4, Neighbor Discovery for IPv6).

- **Direct next-hop:** The next-hop IP belongs to a subnet directly attached to an interface. The kernel resolves the MAC address via `ip neigh` and forwards the frame.
- **Recursive next-hop:** Common in BGP (especially iBGP), where a prefix `203.0.113.0/24` is learned with next-hop `192.0.2.254` (a remote loopback). The router must perform a second FIB lookup for `192.0.2.254` to discover the IGP-learned egress interface and physical next-hop IP.
- **Special route actions:** Linux supports non-forwarding route types that terminate traffic locally without an ARP lookup:
  - `blackhole`: Drops the packet silently.
  - `unreachable`: Drops the packet and sends ICMP Destination Unreachable (Host Unreachable).
  - `prohibit`: Drops the packet and sends ICMP Administratively Prohibited.

> [!TIP]
> Use `blackhole` routes for internal aggregate summaries or DDoS mitigation (`ip route add blackhole 198.51.100.42/32`) so unallocated addresses inside a summary block do not bounce back and forth along a default route.

## Administrative Distance and Metrics

When two different routing sources advertise the *exact same prefix length* (for example, `10.10.0.0/24` from both OSPF and a static route), LPM cannot break the tie. The control plane resolves the tie in two stages:

1. **Administrative Distance (AD) / Route Preference:** Ranks the trustworthiness of the routing source. Lower values win.
2. **Metric:** Ranks competing paths from the *same* protocol (for example, OSPF cost or RIP hop count). Lower values win.

| Route Source | Typical AD (FRR / Cisco) | Linux Kernel Metric Behaviour |
| :--- | :--- | :--- |
| Connected | 0 | Kernel proto, metric 0 |
| Static | 1 | Default metric 0 unless specified (`metric 100`) |
| eBGP | 20 | Daemon installs single best path into FIB |
| OSPF | 110 | Daemon installs best path; `metric` reflects cost |
| IS-IS | 115 | Daemon installs best path |
| iBGP | 200 | Daemon installs single best path into FIB |

In the Linux kernel FIB itself, multiple routes for the same prefix can coexist if they have different `metric` values (priority). For example, two default routes—one with `metric 100` on `eth0` and one with `metric 200` on `eth1`—allow automatic failover if `eth0` loses carrier.

## Forwarding Loops, TTL, and Asymmetric Routing

IP routing is stateless and hop-by-hop: each router evaluates the destination address independently without knowing the path the packet already took.

- **TTL / Hop Limit:** Every router decrements IPv4 TTL (or IPv6 Hop Limit) by 1 before forwarding. If the value reaches 0, the router drops the packet and generates an ICMP Time Exceeded message back to the source. This mechanism bounds the lifetime of forwarding loops.
- **Asymmetric routing:** Forward traffic from A to B can traverse `R1 -> R2 -> R4` while return traffic from B to A traverses `R4 -> R3 -> R1`. Because IP routing only evaluates the destination address, asymmetric paths are valid and common on the Internet and in multi-homed networks. Stateful firewalls or strict Reverse Path Filtering (`rp_filter=1`) placed in only one path will drop asymmetric flows.

## Production Failure Modes

- **Missing return route:** Forward packets reach the destination, but the destination lacks a route back to the source IP. `tcpdump` on the destination shows incoming `SYN` packets with no outgoing `SYN-ACK` on the expected interface (or `SYN-ACK` leaving via an unexpected default gateway).
- **Recursive resolution loop:** Route A points to next-hop B, and route B points to next-hop A (or back to A's subnet through a misconfigured static route). Packets loop until TTL reaches 0.
- **FIB/RIB desynchronization:** A control-plane daemon shows a route in its RIB, but the kernel rejects installation (e.g., unreachable next-hop interface, duplicate route with lower metric, or netlink buffer overflow under BGP full-table churn). Always cross-check `vtysh -c "show ip route"` against `ip route show`.
- **Default route shadowing:** A connected interface goes down without link-state route withdrawal (for example, a static route configured with `onlink` or an upstream bridge that stays `UP`). Traffic falls through to `0.0.0.0/0` or gets blackholed at the dead next-hop.
