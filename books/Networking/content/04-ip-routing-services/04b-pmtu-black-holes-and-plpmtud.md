---
title: 'When PMTUD Fails: the PMTU Cache, TCP MTU Probing and Packetization-Layer
  PMTUD'
---

# When PMTUD Fails: the PMTU Cache, TCP MTU Probing and Packetization-Layer PMTUD

A Path MTU black hole occurs when an intermediate link has a smaller MTU than the sender, yet the sender never receives the ICMP *Fragmentation Needed* (IPv4) or *Packet Too Big* (IPv6) error. Small packets—TCP `SYN`/`SYN-ACK`, DNS queries, and SSH keystrokes—cross the bottleneck untouched, while larger packets—TLS certificates, HTTP responses, and bulk transfers—vanish silently.

## How the Linux PMTU Cache Works

When PMTUD *does* work and the kernel receives a valid ICMP error, Linux does not modify the main routing table. Instead, it creates a **FIB Nexthop Exception (`fnhe`)**—a per-destination cache entry attached to the matching route.

Inspect learned PMTU exceptions with `ip route show cache` or `ip route get`:

```bash
ip route get 198.51.100.50
# 198.51.100.50 via 192.0.2.1 dev eth0 src 192.0.2.10 uid 0
#     cache expires 542sec mtu 1420
```

Key kernel behaviors for the PMTU cache:

- **Expiration (`mtu_expires`):** Learned PMTU entries expire after `net.ipv4.route.mtu_expires` seconds (default `600`, or 10 minutes) so the host periodically re-tests whether the path has healed to a larger MTU.
- **Minimum accepted MTU:** `net.ipv4.route.min_pmtu` (default `552` bytes) prevents malicious or broken ICMP messages from shrinking the PMTU to unusable sizes.
- **Manual flush:** Clearing stale exceptions during incident response requires `ip route flush cache` (or `ip -6 route flush cache`).
- **Disabling PMTUD:** Setting `net.ipv4.ip_no_pmtu_disc=1` clears the `DF` bit on all outgoing IPv4 packets, forcing routers to fragment. This is almost never desirable in modern networks due to router CPU impact and UDP/firewall fragmentation drops.

## TCP MTU Probing (RFC 4821)

When ICMP errors are stripped by a firewall or misconfigured load balancer, standard PMTUD stalls indefinitely. Linux implements **Packetization Layer Path MTU Discovery for TCP (RFC 4821)** via `net.ipv4.tcp_mtu_probing`, which detects black holes from TCP retransmission behavior rather than ICMP.

### Sysctl Modes and Tuning

| Sysctl | Default | Meaning |
| :--- | :--- | :--- |
| `net.ipv4.tcp_mtu_probing` | `0` | `0` = disabled; `1` = enabled only when a black hole is detected; `2` = always probe from `tcp_base_mss` |
| `net.ipv4.tcp_base_mss` | `1024` | Starting MSS when probing activates |
| `net.ipv4.tcp_min_snd_mss` | `48` | Floor below which TCP will not shrink MSS |
| `net.ipv4.tcp_probe_threshold` | `8` | Minimum MSS delta to justify sending a probe |

With `tcp_mtu_probing=1` (the recommended production setting on Linux servers and NAT/tunnel gateways):

1. A TCP connection starts with its normal negotiated MSS (e.g., 1460 bytes).
2. If large segments experience consecutive Retransmission Timeouts (RTOs) while smaller segments (or ACKs) succeed, the kernel flags a suspected PMTU black hole.
3. TCP drops its send MSS down to `tcp_base_mss` (`1024` bytes) so traffic resumes immediately.
4. Once `1024`-byte segments are acknowledged, the kernel sends periodic larger probe segments (binary search / step-up) to converge on the true path MTU without ever needing an ICMP packet.

```bash
# Enable black-hole-triggered TCP MTU probing
sudo sysctl -w net.ipv4.tcp_mtu_probing=1
sudo sysctl -w net.ipv4.tcp_base_mss=1024
```

> [!IMPORTANT]
> Setting `tcp_mtu_probing=2` forces every new TCP connection to start at `tcp_base_mss` (1024 bytes) and probe upward, which can reduce initial congestion-window throughput on healthy 1500-byte paths. Use `1` in general production.

## Packetization-Layer PMTUD (DPLPMTUD, RFC 8899) for QUIC and UDP

UDP protocols cannot rely on kernel TCP state machines, and QUIC (HTTP/3) mandates that endpoints never fragment UDP datagrams. RFC 8899 defines **Datagram Packetization Layer PMTUD (DPLPMTUD)**, implemented directly in userspace QUIC libraries (such as `quiche`, `quic-go`, `msquic`, and `lsquic`):

1. **Base state:** The QUIC endpoint starts at a safe minimum datagram size (1200 bytes, required for QUIC `Initial` packets).
2. **Probing:** The sender transmits padded probe packets (a QUIC `PING` frame plus `PADDING` frames) at candidate sizes (e.g., 1350, 1452, 1472 bytes) with `DF=1` (`IP_MTU_DISCOVER` = `IP_PMTUDISC_PROBE` on Linux sockets).
3. **Confirmation vs. Black Hole:** If the peer acknowledges the packet number of the probe, `PLPMTU` advances to that size. If `MAX_PROBES` (typically 3) go unacknowledged, the probe size is marked invalid and the endpoint stays at the last confirmed size. If previously confirmed packets suddenly suffer persistent loss, DPLPMTUD falls back to the 1200-byte base and re-probes.

Using `IP_PMTUDISC_PROBE` on Linux sockets tells the kernel to set `DF=1` while **ignoring** the kernel's local PMTU cache, allowing userspace DPLPMTUD to test larger sizes safely.

## Diagnosing and Mitigating PMTU Black Holes

When connections hang right after TLS `ClientHello` or stall on large HTTP payloads:

1. **Check socket state with `ss -ti`:** Look for a high `retrans` count, `rto` climbing into seconds, and `pmtu` stuck at `1500` while `mss` remains `1460`.
   ```bash
   ss -ti dst 198.51.100.50
   ```
2. **Check kernel MTU probing counters:**
   ```bash
   nstat -az TcpExtTCPMTUPFail TcpExtTCPMTUPSuccess
   ```
3. **Capture the stall with `tcpdump`:** Repeated retransmissions of the exact same full-size frame (e.g., `length 1514` on Ethernet) with zero `ICMP` errors returning indicates a black hole.
4. **Fix at the right layer:**
   - Permit ICMPv4 Type 3 Code 4 and ICMPv6 Type 2 on all firewalls.
   - Enable `net.ipv4.tcp_mtu_probing=1` on Linux origin servers and proxies.
   - Clamp TCP MSS (`rt mtu`) on tunnel gateways (WireGuard, IPsec, VXLAN) where external clients may not run RFC 4821.
