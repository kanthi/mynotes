---
title: 'Transport: TCP and UDP'
---

# Transport: TCP and UDP

Layer 3 (IP) delivers packets best-effort between hosts: packets can arrive out of order, duplicated, corrupted, or not at all. Layer 4 (Transport) multiplexes traffic across applications on the same host using 16-bit **port numbers** and provides either a reliable, ordered byte stream (**TCP**, RFC 9293) or a minimal, message-oriented datagram service (**UDP**, RFC 768).

![TCP connection lifecycle showing three-way handshake, ESTABLISHED data transfer, four-way FIN close with TIME_WAIT, and RST abort compared with stateless UDP datagrams](../../images/diagram-tcp-state-machine.svg)

## Port Multiplexing and Socket Tuples

A **UDP socket** is typically identified by a 2-tuple or 4-tuple, whereas an established **TCP connection** is uniquely identified by its **4-tuple** (plus protocol):

```text
(protocol, source_ip, source_port, destination_ip, destination_port)
```

Port ranges follow IANA conventions and Linux ephemeral allocation:

- `0–1023`: Well-known / system ports (historically privileged on Unix; controlled by `net.ipv4.ip_unprivileged_port_start`, default `1024`).
- `1024–49151`: Registered ports.
- `32768–60999`: Default Linux ephemeral client port range (`net.ipv4.ip_local_port_range`).

Because TCP identifies each connection by the full 4-tuple, a server listening on `10.0.1.10:443` can serve hundreds of thousands of concurrent clients simultaneously, and a client can open multiple connections to `10.0.1.10:443` as long as each uses a distinct local ephemeral port (or distinct local IP).

## TCP Connection Lifecycle and State Machine

TCP is connection-oriented and stateful. Both endpoints maintain sequence numbers, receive windows, and congestion state.

### Three-Way Handshake (`SYN` → `SYN-ACK` → `ACK`)

1. Client sends `SYN` with an initial sequence number (`ISN_c`), MSS option, Window Scale (`wscale`), SACK Permitted, and Timestamps (`TSval`).
2. Server allocates a lightweight **request sock** in the **SYN backlog** (`net.ipv4.tcp_max_syn_backlog`), replies with `SYN-ACK` carrying `ISN_s`, `ack = ISN_c + 1`, and its own options, and enters `SYN_RECV`.
3. Client replies with `ACK` (`ack = ISN_s + 1`) and enters `ESTABLISHED`.
4. Server moves the completed socket from the SYN queue to the **accept queue** (`net.core.somaxconn`, capped by the application's `listen(backlog)` argument) until the application calls `accept()`.

> [!WARNING]
> If the application calls `accept()` too slowly and the accept queue fills, Linux drops incoming `ACK`s (or sends `RST` if `tcp_abort_on_overflow=1`), causing `ListenOverflows` and `ListenDrops` to increment in `nstat -az TcpExt*`. Always size both `listen(backlog)` and `net.core.somaxconn` (default `4096` on modern kernels) for bursty traffic.

### Graceful Close (`FIN`) vs. Abort (`RST`)

- **Four-way `FIN` close**: Each direction closes independently. The side sending `FIN` first (active closer) transitions through `FIN_WAIT_1` → `FIN_WAIT_2` → `TIME_WAIT` (or `CLOSING` on simultaneous close). The passive closer enters `CLOSE_WAIT` until its application calls `close()`, then sends `FIN` and waits in `LAST_ACK`.
- **`TIME_WAIT` (2 * MSL, fixed 60 s on Linux)**: Only the active closer enters `TIME_WAIT`. It serves two purposes: ensuring the final `ACK` reaches the peer (or re-ACKing a retransmitted `FIN`), and preventing delayed packets from the old connection from being accepted by a new connection reusing the same 4-tuple.
- **`RST` abort**: Immediately tears down the connection without `TIME_WAIT`, discarding any unread or unsent buffered data. Triggered by connecting to a closed port, process crash/kill without draining, or `SO_LINGER` with `l_linger = 0`.

> [!CAUTION]
> Never enable `net.ipv4.tcp_tw_recycle` (removed in Linux 4.12) and avoid `tcp_tw_reuse = 1` on servers behind NAT without understanding timestamps. On servers, `TIME_WAIT` entries cost only ~200 bytes of kernel memory; `TIME_WAIT` port exhaustion normally hits **outbound** proxy/load-balancer clients connecting to a single backend IP:port, which is solved by expanding `ip_local_port_range`, adding client source IPs, or using HTTP keep-alive / connection pooling.

### Flow Control, Congestion Control, and Loss Recovery

TCP separates **flow control** (protecting the receiver) from **congestion control** (protecting the network):

- **Flow control (`rwnd`)**: The receiver advertises its available receive buffer space in every header (`win` scaled by `wscale`). If the application stops reading, `rwnd` shrinks to `0` (`ZeroWindow`), halting the sender until a `Window Update` arrives.
- **Congestion control (`cwnd`)**: The sender limits bytes in flight to `min(cwnd, rwnd)`. Modern Linux production fleets default to **CUBIC** or **BBR** (`net.ipv4.tcp_congestion_control`). BBR estimates bottleneck bandwidth and minimum RTT rather than treating packet loss alone as congestion, dramatically improving throughput on high-BDP (bandwidth-delay product) and lossy WAN paths.
- **Loss recovery**: Selective Acknowledgments (**SACK**, RFC 2018) allow the receiver to report non-contiguous received blocks so the sender retransmits only missing segments rather than the entire window. **RACK-TLP** (RFC 8985, default in modern Linux) uses time-based loss detection rather than counting 3 duplicate ACKs, recovering tail drops much faster.

## UDP: Unreliable, Message-Oriented Datagrams

UDP adds only an 8-byte header (source port, destination port, length, checksum) on top of IP:

- **No handshake, no connection state, no ordering, no built-in retransmission**: Each `sendto()` maps 1:1 to an IP datagram (unless segmented via UDP GSO).
- **Message boundaries preserved**: Reading a UDP socket returns one complete datagram per `recvfrom()`, or truncates if the user buffer is smaller.
- **Checksum**: Mandatory in IPv6; strongly recommended (default on) in IPv4.

UDP is the foundation for protocols that require low latency, custom reliability, or multicast: **DNS**, **NTP**, **WireGuard**, **VXLAN**, **RTP/WebRTC**, and **QUIC (HTTP/3)**. QUIC moves handshake, encryption (TLS 1.3), stream multiplexing, and BBR/CUBIC congestion control into userspace (or kernel-assisted GSO/GRO) over UDP port 443 to eliminate TCP head-of-line blocking across multiplexed streams.

## Inspecting Sockets and Transport Queues on Linux

Use `ss` (from `iproute2`) rather than deprecated `netstat`:

```bash
# Summary of socket counts by state and protocol
ss -s

# Show listening TCP and UDP sockets with owning process and queue depths
ss -tulnp

# Show established TCP sockets with internal RTT, cwnd, congestion algorithm, and retransmits
ss -tin state established

# Filter by destination port and show memory usage (skmem)
ss -tinm 'dport = :443'
```

Reading `ss -tin` output:
- `Recv-Q` / `Send-Q` on `LISTEN` sockets: `Recv-Q` is the current accept queue depth; `Send-Q` is the configured backlog (`somaxconn` cap).
- `Recv-Q` / `Send-Q` on `ESTABLISHED` sockets: bytes queued unread by the application (`Recv-Q`) or unacknowledged/unsent in the kernel send buffer (`Send-Q`).
- `rtt:12.4/1.2`, `cwnd:10`, `bytes_retrans:1460`, `bbr:(bw:125Mbps,mrtt:11.8)`: Direct visibility into transport health without running `tcpdump`.

## Failure Modes Comparison

| Failure Mode | TCP Symptom | UDP Symptom | Primary Metric / Command |
| --- | --- | --- | --- |
| Slow application `accept()` or `read()` | `Recv-Q` climbs to `Send-Q` on `LISTEN`; `ZeroWindow` on `ESTABLISHED` | Kernel `Recv-Q` hits `rmem_max`; `RcvbufErrors` increments | `ss -lnt`, `nstat -az Udp* TcpExt*` |
| Intermediate firewall drops idle state | Long-lived idle connections silently blackhole on next write | NAT/firewall mapping expires; server replies dropped | Enable TCP keepalives or app heartbeats |
| Undersized `SYN` or `accept` backlog | `SYN` drops / retransmissions during traffic spikes | N/A | `nstat -az TcpExtListenOverflows TcpExtListenDrops` |
| Oversized UDP datagrams + PMTUD failure | N/A (TCP clamps MSS) | IP fragmentation loss or silent drops on DF | `ip -s link`, `ping -M do -s <size>` |

A socket is the operating system interface that lets an application send and receive data through a transport protocol. For TCP, a connection is identified by its local and remote addresses and ports; UDP sockets can exchange datagrams without establishing the same connection state. When debugging an application, distinguish the socket API, the transport connection, and the application protocol carried inside it. The [socket overview](https://soykot2910.medium.com/understanding-sockets-the-backbone-of-network-communication-39af33b7303f) introduces this relationship.

See [Sockets, Ports, NAT, and Conntrack](18-sockets-ports-nat-and-conntrack.md) for how stateful firewalls and `nf_conntrack` track both TCP states and pseudo-stateful UDP flows, and [Common Application Protocols](10-common-application-protocols.md) for how HTTP, DNS, TLS, and SSH layer onto TCP and UDP.
