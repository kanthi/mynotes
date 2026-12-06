---
title: 'Linux Neighbour Tables in Production: Timers, Table Limits and ARP Flux'
---

# Linux Neighbour Tables in Production: Timers, Table Limits and ARP Flux

Every IP packet leaving a Linux host for an on-link destination or a next-hop router requires a Layer 2 MAC address. The kernel resolves and caches these IP-to-MAC mappings in the **neighbour subsystem** (`net/core/neighbour.c`), which drives both IPv4 ARP (`arp_tbl`) and IPv6 Neighbor Discovery (`nd_tbl`). On small hosts, default neighbour settings go unnoticed. On Kubernetes nodes, BGP anycast routers, NAT gateways, and high-density virtualisation hosts, default timers, garbage-collection thresholds, and multi-interface ARP behaviour cause silent packet drops, asymmetric routing, and intermittent tail latency.

## Neighbour State Machine

Each entry in the kernel neighbour cache (`ip neigh show`) transitions through a deterministic state machine defined in RFC 4861 (for IPv6) and adapted for Linux ARP:

| State | Meaning | Forwarding Behaviour |
| --- | --- | --- |
| `INCOMPLETE` | Resolution started; solicitations sent, no reply yet | Up to `unres_qlen_bytes` / `unres_qlen` packets queued; older packets dropped |
| `REACHABLE` | Confirmed alive within `base_reachable_time_ms` (randomized 0.5x to 1.5x) | Forwarded immediately without probing |
| `STALE` | Reachability timer expired; entry still usable | Forwarded immediately, transitions to `DELAY` on transmit |
| `DELAY` | Waiting `delay_first_probe_time` (default 5 s) for upper-layer confirmation (e.g. TCP ACK) | Forwarded using cached MAC; moves to `PROBE` if no confirmation arrives |
| `PROBE` | Actively sending unicast ARP/NS probes (`ucast_probes` / `app_solicit`) | Forwarded using cached MAC until `retx_time_ms` * probes expires, then `FAILED` |
| `FAILED` | All probes timed out | Next packet triggers new resolution or returns `EHOSTUNREACH` |
| `PERMANENT` | Static administrative entry (`nud permanent`) | Never expires or probed |
| `NOARP` | Interface has no L2 address resolution (e.g. `lo`, WireGuard, TUN) | No resolution performed |

Inspect live state and per-interface timers with `iproute2` and `sysctl`:

```bash
# Show IPv4 and IPv6 neighbour entries with timers and reference counts
ip -s neigh show

# Inspect IPv4 neighbour sysctls for eth0
sysctl -a 2>/dev/null | grep -E 'net\.ipv4\.neigh\.(default|eth0)\.'

# Inspect IPv6 neighbour sysctls for eth0
sysctl -a 2>/dev/null | grep -E 'net\.ipv6\.neigh\.(default|eth0)\.'
```

> [!NOTE]
> Upper-layer protocols such as TCP confirm reachability directly to the neighbour cache via `dst_confirm_neigh()` when forward progress occurs (for example, receiving a valid ACK for sent data). UDP and forwarded transit traffic on a router do not provide this confirmation, so routers rely heavily on `DELAY` transitioning to `PROBE` and unicast ARP/NS replies.

## Reachability Timers and Queue Limits

Linux randomizes the `REACHABLE` lifetime between `0.5 * base_reachable_time_ms` and `1.5 * base_reachable_time_ms` (default base is `30000` ms, yielding 15–45 s) to prevent synchronized ARP/NS storms across a fleet. Once `STALE`, an entry is not probed until traffic actually uses it.

Key per-interface knobs under `/proc/sys/net/ipv{4,6}/neigh/<iface>/`:

- `base_reachable_time_ms` (default `30000`): Base window before `REACHABLE` becomes `STALE`. Increasing this on stable data-center fabrics reduces unicast ARP/NS chatter, at the cost of slower detection if a MAC moves without gratuitous ARP.
- `retrans_time_ms` (default `1000`): Interval between solicitation retransmissions in `INCOMPLETE` and `PROBE`.
- `ucast_solicit` (default `3`): Unicast probes sent in `PROBE` before falling back to multicast/broadcast (`mcast_solicit`, default `3`) or failing.
- `unres_qlen_bytes` (default `65536` or `131072` depending on kernel): Maximum socket-buffer memory queued per unresolved neighbour in `INCOMPLETE`. When a burst of UDP or QUIC packets hits an unresolved next hop, packets beyond this cap are tail-dropped before the first ARP reply arrives.
- `proxy_qlen` (default `64`): Queue depth for delayed proxy ARP replies.

```bash
# Observe neighbour resolution failures and queue drops
nstat -az IpExt* Neigh* 2>/dev/null
cat /proc/net/stat/arp_cache
cat /proc/net/stat/ndisc_cache
```

The `/proc/net/stat/arp_cache` and `/proc/net/stat/ndisc_cache` counters expose per-CPU statistics (`entries`, `allocs`, `destroys`, `hash_grows`, `lookups`, `hits`, `res_failed`, `rcv_probes_mcast`, `rcv_probes_ucast`, `periodic_gc_runs`, `forced_gc_runs`, `table_fulls`). Non-zero `table_fulls` or rising `forced_gc_runs` indicates the table is undersized for the working set.

## Table Limits and Neighbour Cache Overflow

The Linux neighbour table is bounded globally per address family by three thresholds under `net.ipv4.neigh.default` and `net.ipv6.neigh.default`:

| Sysctl | Default | Behaviour When Crossed |
| --- | --- | --- |
| `gc_thresh1` | `128` | Below this count, periodic garbage collection does not run |
| `gc_thresh2` | `512` | Soft limit: periodic GC becomes aggressive, evicting `STALE` entries older than `gc_stale_time` (60 s) or 5 s under pressure |
| `gc_thresh3` | `1024` | Hard limit: synchronous forced GC runs; if the table remains full, new allocations fail with `ENOBUFS` (`neighbour: arp_cache: neighbor table overflow!`) |

In modern containerised environments (Kubernetes clusters with flat L2 overlays, MetalLB/Cilium L2 announcements, large `/16` VPCs, or IPv6 `/64` SLAAC scanning), a single host can easily communicate with more than 1,024 L2 peers simultaneously. When `gc_thresh3` is reached, `dmesg` logs `neighbor table overflow!`, new connections stall with `ENOBUFS`, and existing `STALE` entries thrash.

```bash
# Production sizing for high-density nodes, routers, and load balancers
cat <<'EOF' | sudo tee /etc/sysctl.d/90-neigh-limits.conf
net.ipv4.neigh.default.gc_thresh1 = 4096
net.ipv4.neigh.default.gc_thresh2 = 8192
net.ipv4.neigh.default.gc_thresh3 = 16384

net.ipv6.neigh.default.gc_thresh1 = 4096
net.ipv6.neigh.default.gc_thresh2 = 8192
net.ipv6.neigh.default.gc_thresh3 = 16384
EOF
sudo sysctl --system
```

> [!WARNING]
> Setting `gc_thresh3` to a very large value on an internet-facing router without rate-limiting or filtering exposes the host to neighbour-cache exhaustion via IPv6 `/64` scanning attacks (forcing `INCOMPLETE` entries for thousands of non-existent addresses). Keep `gc_thresh2` and `gc_thresh3` proportional to actual L2 segment size and monitor `table_fulls` and `entries`.

## ARP Flux and Multi-Homed Hosts

Linux implements the **weak host model** by default: an IP address belongs to the host as a whole, not exclusively to the interface on which it is configured. When a host has two interfaces connected to the same Layer 2 broadcast domain (or two VLANs bridged upstream, or multiple NICs on the same subnet for management and data), **ARP flux** occurs:

1. Host A has `eth0` (`10.0.10.10/24`, MAC `aa:aa:...`) and `eth1` (`10.0.10.11/24`, MAC `bb:bb:...`) on the same L2 segment.
2. A peer sends a broadcast ARP Who-Has for `10.0.10.10`.
3. Both `eth0` and `eth1` receive the broadcast. Because `10.0.10.10` is a local address on the host, the kernel may reply out of **both** `eth0` and `eth1`, or reply from `eth1` with `eth1`'s MAC address (`bb:bb:...`).
4. Peers overwrite their ARP cache for `10.0.10.10` with whichever reply arrived last. Traffic destined for `10.0.10.10` flaps between NICs, breaks switch port-security, or bypasses per-interface firewall/QoS rules.

The dual problem occurs on outbound ARP requests: the kernel may send an ARP Who-Has out of `eth0` using `10.0.10.11` (from `eth1`) as the sender IP (`arp_announce = 0`), polluting peers' ARP tables.

### Fixing ARP Flux with `arp_ignore` and `arp_announce`

Two sysctls under `net.ipv4.conf.<iface>` (and `all`) control this behaviour:

- `arp_ignore`: Controls which local IPs the kernel answers ARP requests for on an interface.
  - `0` (default): Reply for any local IP configured on any interface.
  - `1`: Reply only if the target IP is configured on the **incoming** interface.
  - `2`: Same as `1`, plus the sender IP must be in the same subnet as the target IP on that interface.
- `arp_announce`: Controls which source IP is placed in the ARP sender protocol address field on outbound ARP requests.
  - `0` (default): Use any local IP configured on any interface.
  - `1`: Try to avoid local addresses not in the target's subnet for this interface.
  - `2`: Always use the best local address configured on the **outgoing** interface for the target subnet.

```bash
# Enforce strict per-interface ARP behaviour on multi-homed or VIP hosts
cat <<'EOF' | sudo tee /etc/sysctl.d/91-arp-flux.conf
net.ipv4.conf.all.arp_ignore = 1
net.ipv4.conf.default.arp_ignore = 1
net.ipv4.conf.all.arp_announce = 2
net.ipv4.conf.default.arp_announce = 2
EOF
sudo sysctl --system
```

> [!IMPORTANT]
> If the host terminates VIPs on `lo` (for example, DSR load balancing with LVS/IPVS, Anycast BGP, or Keepalived/FRR loopbacks) and *must* answer ARP on `eth0` for an IP on `lo` (or suppress ARP entirely on `lo` while answering on `eth0`), `arp_ignore = 1` will stop `eth0` from answering for `lo` addresses. On DSR backends, set `arp_ignore = 1` and `arp_announce = 2` on the physical NICs so the backend *never* answers ARP for the VIP on `lo`. On L2 VIP routers where the physical NIC *should* answer, bind the VIP to the physical NIC rather than `lo`, or use `arp_ignore = 0` selectively.

### `arp_filter` for Asymmetric Multi-Path Subnets

When two interfaces share the same subnet and asymmetric routing is present, `net.ipv4.conf.<iface>.arp_filter = 1` instructs the kernel to perform a reverse-route lookup on incoming ARP requests and reply only if the kernel's routing table would route the reply back out of the same interface. Unlike `arp_ignore = 1`, `arp_filter = 1` relies on the routing table (`ip route get`), so policy routing rules (`ip rule`) affect it directly.

## Failure Modes and Verification

| Symptom | Root Cause | Diagnostic Command | Remediation |
| --- | --- | --- | --- |
| `ENOBUFS` / `neighbor table overflow!` in `dmesg` | Active L2 peers exceed `gc_thresh3` | `grep -H . /proc/net/stat/arp_cache` | Increase `gc_thresh1/2/3` |
| First packets of a UDP/QUIC burst dropped | `INCOMPLETE` queue exceeds `unres_qlen_bytes` | `ss -u -i` + `tcpdump -ni eth0 arp` | Increase `unres_qlen_bytes` |
| MAC address for an IP flips between two NICs | ARP flux (`arp_ignore=0`, `arp_announce=0`) | `arping -I eth0 <ip>` or `tcpdump -e arp` | Set `arp_ignore=1`, `arp_announce=2` |
| Traffic stalls 5+ seconds after L2 failover | Peer still holds `REACHABLE` MAC; no GARP received | `ip neigh show dev eth0` | Send gratuitous ARP on failover; lower `base_reachable_time_ms` if needed |

Verify live ARP behaviour on a multi-homed host using `tcpdump` while probing from a peer:

```bash
# Capture ARP traffic with link-layer MAC headers (-e) across all interfaces
sudo tcpdump -enni any arp
```

Every ARP Reply should carry the MAC address of the interface that owns the target IP, and every ARP Request should carry the source IP belonging to the egress interface. See [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md) for protocol packet formats and [Host Forwarding and Routing Intro](11-host-forwarding-and-routing-intro.md) for how the routing table selects the egress interface before neighbour lookup runs.
