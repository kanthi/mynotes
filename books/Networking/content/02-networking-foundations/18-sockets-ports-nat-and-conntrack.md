---
title: '18. Sockets, Ports, NAT, and Linux conntrack'
---

# Sockets, Ports, NAT, and Linux `conntrack`

Every TCP or UDP packet arriving at a Linux host is demultiplexed by the kernel using a 5-tuple: `(protocol, source IP, source port, destination IP, destination port)`. Sockets are the kernel's endpoint abstraction for those 5-tuples, ports distinguish concurrent flows on the same IP address, Network Address Translation (NAT) rewrites addresses and ports at boundaries, and `nf_conntrack` maintains the stateful translation table that lets return traffic find its way back.

![5-tuple sockets, SNAT rewriting, and Linux conntrack state](../../images/diagram-sockets-nat-conntrack.svg)

## Sockets and the 5-Tuple

A socket is a kernel data structure (`struct sock` in Linux) bound to a protocol family (`AF_INET` or `AF_INET6`), a transport type (`SOCK_STREAM` for TCP, `SOCK_DGRAM` for UDP), and a local/remote address pair.

- **Listening sockets** bind only the local tuple `(protocol, local_ip, local_port)`—often with `0.0.0.0` or `::` as a wildcard—and sit in the `LISTEN` state. They do not carry application data; they accept incoming SYNs and spawn connected child sockets.
- **Connected sockets** bind the full 5-tuple. Two clients behind different IPs (or different source ports on the same IP) connecting to `203.0.113.10:443` produce distinct 5-tuples and therefore distinct `struct sock` instances in the kernel's `ehash` (established hash) table.

### `SO_REUSEADDR` and `SO_REUSEPORT`

Two socket options govern port sharing on modern Linux systems:

| Option | Purpose | Production Behavior |
| :--- | :--- | :--- |
| `SO_REUSEADDR` | Allows binding a local port when existing sockets on that port are in `TIME_WAIT` | Essential for fast service restarts; prevents `EADDRINUSE` during graceful reload |
| `SO_REUSEPORT` | Allows multiple sockets (across threads or processes) to bind the exact same `(ip, port)` | Kernel hashes incoming 5-tuples across listening sockets; eliminates single-acceptor lock contention |

> [!WARNING]
> With `SO_REUSEPORT`, all sockets sharing the port must belong to the same effective UID, and if a worker process exits abruptly, queued packets in its specific listen queue can be dropped unless eBPF `BPF_PROG_TYPE_SK_REUSEPORT` is used to steer around dead sockets.

### Inspecting Live Sockets with `ss`

The `ss` utility reads netlink (`NETLINK_SOCK_DIAG`) directly from the kernel without walking `/proc/net/tcp`, making it fast even on hosts with hundreds of thousands of connections:

```bash
# Show TCP/UDP listening and established sockets with process info, timers, and internal TCP metrics
ss -tunapio state established
```

Key flags:
- `-t` / `-u`: TCP and UDP.
- `-n`: skip reverse DNS and `/etc/services` lookups.
- `-p`: show owning PID and process name.
- `-i`: show internal TCP state (`cwnd`, `rtt`, `retrans`, `pacing_rate`).
- `-o`: show active timers (`on`, `keepalive`, `timewait`).

## Ephemeral Ports and `TIME_WAIT`

When a client calls `connect()` without an explicit `bind()`, the kernel selects an ephemeral source port from `net.ipv4.ip_local_port_range` (default `32768 60999` on Linux, yielding 28,232 ports).

When a TCP connection closes actively, the side that sends the final `ACK` enters `TIME_WAIT` for `2 * MSL` (hardcoded to 60 seconds in Linux). `TIME_WAIT` prevents delayed duplicate segments from an old connection from corrupting a newly opened connection with the identical 5-tuple.

### Port Exhaustion Math

Because a 5-tuple is unique per `(src_ip, src_port, dst_ip, dst_port)`:
- A client talking to **one** upstream `(dst_ip, dst_port)` from **one** `src_ip` is capped at `len(ip_local_port_range)` concurrent connections (or ~470 new connections/sec if connections close immediately and sit in 60s `TIME_WAIT`).
- Talking to **multiple** destination IPs or ports reuses the same ephemeral port space because the 5-tuple differs.

```bash
# Check current ephemeral port range and TIME_WAIT reuse setting
sysctl net.ipv4.ip_local_port_range net.ipv4.tcp_tw_reuse net.ipv4.ip_local_reserved_ports
```

> [!TIP]
> Set `net.ipv4.tcp_tw_reuse = 2` (loopback-only, the modern default on newer kernels) or `1` (global for outbound client connections using TCP timestamps, RFC 1323) rather than disabling `TIME_WAIT`. Never enable the removed `tcp_tw_recycle` knob—it broke clients behind shared NATs.

## Network Address Translation (NAT)

NAT rewrites IP addresses and/or transport ports as packets traverse a router or host firewall, decoupling internal addressing from external routing.

| Variant | Direction / Hook | What Changes | Common Use Case |
| :--- | :--- | :--- | :--- |
| **SNAT** | Egress (`POSTROUTING`) | Source IP (and source port on collision) | Private RFC 1918 / RFC 6598 hosts reaching the public internet |
| **Masquerade** | Egress (`POSTROUTING`) | Dynamic SNAT using the egress interface's primary IP | DHCP/dynamic WAN links; flushes conntrack entries if interface goes down |
| **DNAT** | Ingress (`PREROUTING`) | Destination IP (and optionally destination port) | Port forwarding, L4 load balancing, Kubernetes `NodePort`/`ClusterIP` |
| **CGNAT** | ISP edge | Private/RFC 6598 (`100.64.0.0/10`) to shared public IPv4 pool | Carrier-grade IPv4 conservation |
| **464XLAT / NAT64** | IPv6-only boundary | IPv6 to IPv4 header + address translation (RFC 6146) | IPv6-only data centers and mobile networks reaching legacy IPv4 |

### Why Port Translation (NAPT) Is Mandatory for Many-to-One SNAT

If two internal hosts (`10.0.1.10:51000` and `10.0.1.11:51000`) both connect to `93.184.216.34:443` through a gateway with one public IP `198.51.100.2`, rewriting only the source IP creates two identical external 5-tuples. The gateway resolves the collision by allocating a free source port (e.g., `198.51.100.2:40122` for the second host) and recording both translations in `nf_conntrack`.

## Linux `nf_conntrack` Architecture

`nf_conntrack` is the Netfilter connection tracking subsystem. It sits inside the kernel packet path and classifies every packet into a flow state before NAT or stateful firewall rules evaluate it.

![Linux sockets, ephemeral ports, SNAT, and nf_conntrack state](../../images/diagram-nat-conntrack-table.svg)

### Netfilter Hooks and Packet Flow

1. **`PREROUTING`**: Packet arrives on an ingress interface. `nf_conntrack` hashes the 5-tuple and looks up an existing `nf_conn` entry (or allocates a new one in `NEW` state). DNAT rules run here *before* the routing decision.
2. **Routing Decision**: The kernel checks whether the (possibly DNATed) destination IP is local (`INPUT`) or remote (`FORWARD`).
3. **`INPUT` / `FORWARD` / `OUTPUT`**: Stateful firewall rules match `ct state established,related` or `ct state new`. Locally generated packets enter `nf_conntrack` at `OUTPUT`.
4. **`POSTROUTING`**: SNAT / Masquerade rules rewrite the source IP/port *after* routing, updating the reply tuple in the `nf_conn` entry so return packets are automatically un-SNATed in `PREROUTING`.

### `conntrack` States

- **`NEW`**: First packet of a flow seen by the table (e.g., TCP `SYN`, initial UDP datagram).
- **`ESTABLISHED`**: Traffic has been observed in both directions (reply tuple matched).
- **`RELATED`**: A new flow associated with an existing `ESTABLISHED` flow (e.g., ICMP Time Exceeded / Fragmentation Needed errors referencing an active TCP flow, or FTP passive data channels via helpers).
- **`INVALID`**: Packet fails state validation (e.g., TCP `ACK` with no matching entry, out-of-window sequence number when `nf_conntrack_tcp_be_liberal=0`).
- **`UNTRACKED`**: Explicitly bypassed via `notrack` in the `raw` / `prerouting` chain (priority `-300`).

### Modern `nftables` NAT Configuration

`iptables` is legacy; production Linux systems (Debian 12+, Ubuntu 24.04+, RHEL 9+, Fedora) use `nftables`:

```nft
table inet nat {
    chain prerouting {
        type nat hook prerouting priority dstnat; policy accept;
        # DNAT external TCP/443 to internal backend
        iifname "eth0" tcp dport 443 dnat ip to 10.20.0.50:8443
    }

    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        # SNAT internal subnet to fixed public IP
        ip saddr 10.20.0.0/24 oifname "eth0" snat ip to 198.51.100.2
    }
}
```

> [!NOTE]
> `nf_conntrack` only executes NAT rules on the **first** packet (`NEW`) of a connection. Every subsequent packet in either direction skips the `nat` table chains and is translated directly from the cached `nf_conn` original and reply tuples.

## Hands-On Lab: Tracing SNAT and `conntrack` with Network Namespaces

The script below creates two isolated Linux network namespaces (`ns-client` and `ns-server`) bridged through the root namespace acting as a NAT router, then inspects the live `conntrack` entry:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Create namespaces and veth pairs
ip netns add ns-client
ip netns add ns-server
ip link add veth-c type veth peer name veth-c-ns
ip link add veth-s type veth peer name veth-s-ns
ip link set veth-c-ns netns ns-client
ip link set veth-s-ns netns ns-server

# Configure client (10.10.1.2/24) -> router (10.10.1.1/24)
ip addr add 10.10.1.1/24 dev veth-c && ip link set veth-c up
ip -n ns-client addr add 10.10.1.2/24 dev veth-c-ns
ip -n ns-client link set veth-c-ns up
ip -n ns-client route add default via 10.10.1.1

# Configure router (198.51.100.1/24) -> server (198.51.100.2/24)
ip addr add 198.51.100.1/24 dev veth-s && ip link set veth-s up
ip -n ns-server addr add 198.51.100.2/24 dev veth-s-ns
ip -n ns-server link set veth-s-ns up
ip -n ns-server route add default via 198.51.100.1

# Enable forwarding and apply nftables SNAT
sysctl -w net.ipv4.ip_forward=1 >/dev/null
nft add table ip lab_nat
nft add chain ip lab_nat post '{ type nat hook postrouting priority srcnat; }'
nft add rule ip lab_nat post ip saddr 10.10.1.0/24 oifname "veth-s" snat to 198.51.100.1

# Start a listener in ns-server and connect from ns-client
ip netns exec ns-server python3 -m http.server 8080 >/dev/null 2>&1 &
SRV_PID=$!
sleep 0.5
ip netns exec ns-client curl -s http://198.51.100.2:8080 >/dev/null

# Inspect the conntrack entry created by the flow
conntrack -L -p tcp --dport 8080

# Cleanup
kill "$SRV_PID" 2>/dev/null || true
nft delete table ip lab_nat
ip netns del ns-client
ip netns del ns-server
```

Expected `conntrack -L` output shows both the original tuple (`src=10.10.1.2 dst=198.51.100.2`) and the translated reply tuple (`src=198.51.100.2 dst=198.51.100.1`):

```text
tcp      6 119 TIME_WAIT src=10.10.1.2 dst=198.51.100.2 sport=49152 dport=8080 src=198.51.100.2 dst=198.51.100.1 sport=8080 dport=49152 [ASSURED] mark=0 use=1
```

## Production Failure Modes

### 1. `nf_conntrack: table full, dropping packet`

Every tracked flow consumes ~320 bytes of kernel slab memory. When `conntrack -C` reaches `net.netfilter.nf_conntrack_max`, the kernel silently drops `NEW` packets.

- **Diagnosis**:
  ```bash
  conntrack -S
  cat /proc/sys/net/netfilter/nf_conntrack_count /proc/sys/net/netfilter/nf_conntrack_max
  ```
- **Remediation**:
  - Size `nf_conntrack_max` and `nf_conntrack_buckets` (`hashsize = max / 4`) appropriately for RAM.
  - For high-throughput stateless services (BGP routers, L4 DSR load balancers, DNS authoritative servers), bypass tracking with `notrack` in `nftables` `prerouting`/`output` chains at `priority raw`.

### 2. SNAT Port Collisions on High-Churn Gateways

In dense Kubernetes nodes (`kube-proxy` iptables/nftables mode) or NAT gateways, parallel threads performing SNAT for different pods to the same external `(dst_ip, dst_port)` can race for the same source port, resulting in dropped `SYN` packets and 1-second TCP retransmission stalls (`insert_failed` increments in `conntrack -S`).

- **Remediation**: Use `random-fully` in SNAT rules (`snat to 198.51.100.1 random,persistent` or `fully-random` in nftables), migrate `kube-proxy` to eBPF (`Cilium` without `kube-proxy`), or allocate multiple egress SNAT IPs.

### 3. Asymmetric Routing Breaks Stateful Tracking

If outbound `SYN` packets leave via `gw-a` (which holds the `nf_conntrack` entry) and return `SYN-ACK` packets arrive via `gw-b`, `gw-b` marks the `SYN-ACK` as `INVALID` and drops it. Stateful firewalls and NAT gateways require symmetric paths—either via ECMP consistent hashing, BGP path symmetry, or `conntrackd` state synchronization between active/standby pairs.

### 4. UDP Timeout Expiration on Long-Lived Flows

Unlike TCP (default `ESTABLISHED` timeout 432,000s / 5 days in older kernels, 43,200s / 12h in newer), `nf_conntrack_udp_timeout` defaults to 30 seconds (`120s` once `ASSURED`). Idle QUIC (HTTP/3) or WireGuard tunnels without keepalives lose their NAT mapping, causing the remote peer's packets to be dropped or re-mapped to a new external port.

- **Remediation**: Configure application keepalives (e.g., WireGuard `PersistentKeepalive = 25`, QUIC `max_idle_timeout` + ping frames) shorter than 30 seconds rather than inflating global conntrack UDP timeouts on shared NAT gateways.
