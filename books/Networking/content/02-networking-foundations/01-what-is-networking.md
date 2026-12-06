---
title: What Is Networking?
---

# What Is Networking?

Computer networking is the engineering of moving structured state—streams of bytes—between isolated compute nodes across physical or virtual media under constraints of finite bandwidth, non-zero propagation delay, queueing, and partial failure. Every protocol from Ethernet to QUIC exists to manage those four physical constraints.

## Packet Switching vs. Circuit Switching

Early telecommunications networks used **circuit switching**: before any data moved, switches reserved a dedicated physical or time-slot path end-to-end for the duration of a session. Idle silence wasted reserved capacity, and a single link cut broke the call.

Modern IP networks use **packet switching** with **statistical multiplexing**:

- Data is sliced into discrete units (**packets**) carrying self-contained addressing headers.
- Routers and switches share links dynamically across all active flows, forwarding each packet independently based on its header.
- When multiple flows burst toward the same egress interface simultaneously, packets wait in a **buffer (queue)** rather than being blocked at call setup.

Statistical multiplexing maximizes link utilization, but it introduces two unavoidable behaviors: **variable queueing delay (jitter)** and **buffer-overflow packet loss**.

## Core Building Blocks

Every network—from two containers on a laptop to a global backbone—is built from four orthogonal mechanisms:

1. **Links and Framing**: Physical or virtual channels (copper, optical fiber, radio, or kernel `veth` pairs) that serialize bits into bounded frames with error detection.
2. **Addressing and Identity**:
   - **Link-layer address (MAC)**: Identifies a NIC on a single local segment.
   - **Network-layer address (IPv4/IPv6)**: Topological locator that enables hop-by-hop routing across interconnected networks.
   - **Ports and DNS**: Transport ports (`TCP/443`, `UDP/53`) demultiplex flows to specific host sockets; DNS maps human names to IP addresses.
3. **Switching vs. Routing**: Switching forwards frames within a single Layer 2 broadcast domain using exact MAC lookups. Routing forwards packets across distinct IP subnets using longest-prefix match lookups.
4. **Plane Separation**: Production devices separate the **data plane** (forwarding packets at line rate), the **control plane** (computing routes via BGP/OSPF), and the **management plane** (SSH, gNMI, SNMP telemetry). See [Control, Data, and Management Planes](12-control-data-management-planes.md).

## Fundamental Performance Metrics

Understanding network performance requires separating four distinct components of delay and capacity:

| Metric | Definition | Physical / Engineering Bound |
| :--- | :--- | :--- |
| **Bandwidth (Capacity)** | Maximum bit rate a link can serialize | NIC / optic speed (e.g., 1 Gbps, 10 Gbps, 400 Gbps) |
| **Propagation Delay** | Time for a signal to cross the physical medium | Speed of light in fiber ($\approx 200,000\text{ km/s}$, or $\approx 5\text{ }\mu\text{s/km}$) |
| **Serialization Delay** | Time to clock all bits of a packet onto the wire | $\text{Packet Size (bits)} / \text{Link Rate (bps)}$ |
| **Queueing Delay** | Time a packet waits in switch/NIC buffers | Traffic burstiness, queue depth, and AQM policy |
| **Jitter** | Variation in packet inter-arrival delay | Queueing variance across competing flows |

> [!NOTE]
> Adding more bandwidth reduces **serialization delay**, not **propagation delay**. Upgrading a transoceanic link from 1 Gbps to 100 Gbps does not make a single 64-byte `ping` across the Atlantic faster; the speed of light in fiber sets the floor.

### Bandwidth-Delay Product (BDP)

The volume of unacknowledged data that must be in flight to keep a path full is the **Bandwidth-Delay Product**:

$$\text{BDP (bytes)} = \frac{\text{Bandwidth (bps)} \times \text{RTT (seconds)}}{8}$$

On a 10 Gbps path with a 40 ms round-trip time (RTT), $\text{BDP} = (10^{10} \times 0.04) / 8 = 50\text{ MB}$. If a host's TCP send/receive buffer is capped below 50 MB, the sender stalls waiting for ACKs and never saturates the 10 Gbps link.

## Measuring Live Path Behavior on Linux

Inspect latency, per-hop path delay, and active TCP socket congestion state directly from a Linux host:

```bash
# Measure RTT and jitter over 10 probes
ping -c 10 -i 0.2 1.1.1.1

# Trace hop-by-hop latency and packet loss continuously
mtr -r -c 20 -n 1.1.1.1

# Inspect live TCP socket metrics (RTT, cwnd, retransmits, pacing rate)
ss -tin state established
```

To measure raw unidirectional throughput and UDP loss/jitter between two endpoints (`server` and `client`):

```bash
# On the receiver
iperf3 -s

# On the sender (TCP throughput, 4 parallel streams)
iperf3 -c <server-ip> -P 4 -t 10

# On the sender (UDP jitter and packet loss at 100 Mbps)
iperf3 -c <server-ip> -u -b 100M -t 10
```

## Failure-Mode Analysis

### High Link Speed with Low Single-Flow Throughput

- **Symptom**: `ethtool` confirms a 10 Gbps link, `iperf3` shows zero packet loss, yet a single TCP transfer stalls around 150–300 Mbps.
- **Cause**: High RTT combined with small OS TCP socket buffers (`net.ipv4.tcp_rmem` / `tcp_wmem`) or unscaled TCP windows (`net.ipv4.tcp_window_scaling=0`) caps in-flight data below the path's BDP.
- **Fix**: Check `ss -tin` for `cwnd` and `rcv_space` limits, enable TCP window scaling, and tune `tcp_rmem`/`tcp_wmem` max values for high-BDP WAN paths.

### Bufferbloat Spiking Tail Latency

- **Symptom**: Idle `ping` RTT is 5 ms, but as soon as a large upload or backup starts, `ping` jumps to 250+ ms and interactive SSH/VoIP stutters.
- **Cause**: Oversized, unmanaged FIFO queues in a home router, hypervisor vSwitch, or WAN CPE hold hundreds of milliseconds of packets instead of dropping or ECN-marking early.
- **Fix**: Enable Active Queue Management (AQM) such as `fq_codel` or `cake` on Linux bottlenecks (`tc qdisc replace dev eth0 root fq_codel`).

### Asymmetric Path Blackholing

- **Symptom**: Packet captures on the destination host confirm `ICMP Echo Request` arrives, but the sender reports 100% packet loss.
- **Cause**: Forward routing succeeds, but the return path lacks a valid route, hits a stateful firewall that never saw the forward flow, or fails Reverse Path Filtering (`rp_filter`).
- **Fix**: Run `tcpdump` on both ends simultaneously to isolate whether the forward or return path is dropping packets, then inspect return routing tables and firewall states.

## Related Chapters

- [TCP/IP and the Layered Stack](02-tcpip-and-layered-models.md)
- [Packets, Frames, Encapsulation](03-packets-frames-encapsulation.md)
- [Control, Data, and Management Planes](12-control-data-management-planes.md)
