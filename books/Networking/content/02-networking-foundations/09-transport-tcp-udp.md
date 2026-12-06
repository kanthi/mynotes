---
title: 'Transport: TCP and UDP'
---

# Transport: TCP and UDP

The **transport layer** delivers data to the correct **process** on a host using **ports**, with different reliability and connection models.

![TCP connection lifecycle showing three-way handshake, ESTABLISHED data transfer, four-way FIN close with TIME_WAIT, and RST abort compared with stateless UDP datagrams](../../images/diagram-tcp-state-machine.svg)

## Learning goals

- Explain 5-tuples and port roles
- Contrast TCP and UDP services
- Read basic TCP handshake and teardown signals
- Use `ss` to inspect listeners and connections

## Ports and sockets

- Port: 16-bit number (0–65535)
- **Well-known** ports (e.g. 22 SSH, 53 DNS, 80 HTTP) vs **ephemeral** client ports
- Socket: local address + port (+ protocol), often with peer

**5-tuple:** protocol, src IP, src port, dst IP, dst port — identifies a conversation.

```bash
ss -tulpn
ss -tan
ss -uan
```

## UDP

| Property | UDP |
|----------|-----|
| Connection | None |
| Reliability | None (app may add) |
| Ordering | Not guaranteed |
| Header | Lightweight |
| Use cases | DNS, DHCP, many tunnels, telemetry, real-time |

```bash
# one-shot listener / client ideas
nc -u -l -p 9999
nc -u <peer> 9999
```

## TCP

| Property | TCP |
|----------|-----|
| Connection | Yes (stateful) |
| Reliability | Ack, retransmit |
| Ordering | Byte stream reassembly |
| Flow / congestion control | Yes |
| Use cases | SSH, HTTP, BGP, config APIs |

### Three-way handshake (must know)

1. Client → Server: **SYN**
2. Server → Client: **SYN-ACK**
3. Client → Server: **ACK**

Then data can flow. Teardown uses **FIN**/**ACK** (or **RST** for abort).

```bash
tcpdump -ni eth1 'tcp port 22'
```

### States (operator view)

| State | Meaning |
|-------|---------|
| LISTEN | Waiting for connections |
| SYN-SENT / SYN-RECV | Handshake in progress |
| ESTABLISHED | Data transfer |
| TIME-WAIT | Waiting to be sure old segments die |
| CLOSE-WAIT / FIN-WAIT | Teardown in progress |

## TCP vs UDP selection

| Need | Prefer |
|------|--------|
| Reliable byte stream | TCP |
| Simple request/response, app handles loss | UDP |
| Multicast / lightweight tunnel outer | Often UDP |
| Head-of-line sensitivity | Design carefully (HTTP/2 vs QUIC later topics) |

## NAT and transports (preview)

NAT devices track **transport** state (especially TCP). UDP mappings time out differently. Edge/NAT chapter expands this.

## Security basics

- **Do not** expose admin TCP ports to untrusted networks without policy
- Spoofing and scan noise are normal on open nets
- TLS usually rides **on TCP** (or QUIC on UDP)—app layer crypto

## TCP state machine (operator view)

```text
CLOSED → SYN_SENT → ESTABLISHED → FIN_WAIT_* → TIME_WAIT → CLOSED
              ↘ (listen) LISTEN → SYN_RCVD → ESTABLISHED → CLOSE_WAIT → LAST_ACK → CLOSED
```

| State you see (`ss` / `netstat`) | Meaning |
|----------------------------------|---------|
| `LISTEN` | Server bound, waiting for SYN |
| `ESTAB` / `ESTABLISHED` | Data can flow |
| `TIME-WAIT` | Local side closed; holding tuple so delayed segments die (normal after busy services) |
| `CLOSE-WAIT` | Peer closed; **your app** must close its side (often a bug if stuck) |
| `SYN-SENT` | Client waiting for SYN-ACK (firewall/blackhole if stuck) |

**Flow control vs congestion control:** window advertisements limit *receiver* buffer pressure; congestion control (slow start, Reno/CUBIC, …) limits *network* load. Both shrink effective throughput; do not “tune sysctls” before measuring.

**UDP:** no handshake, no stream—each datagram is independent. Good for DNS, DHCP, QUIC’s outer path, and lab pings of custom apps. Reliability, if needed, is **your** application’s job.

## Three-way handshake and teardown (why captures look busy)

1. Client → Server: `SYN` (seq=c)
2. Server → Client: `SYN-ACK` (seq=s, ack=c+1)
3. Client → Server: `ACK` (ack=s+1)

Teardown is often four segments (`FIN`/`ACK` each way) or `RST` on abort. In labs, filter `tcp.flags.syn==1 or tcp.flags.fin==1 or tcp.flags.reset==1` in Wireshark/tshark to see only control.

## Lab sketch

1. `ss -tulpn` on a node before/after starting SSH
2. Capture handshake for SSH (`tcpdump -ni any port 22`)
3. `nc` UDP echo between two lab hosts
4. Force a stuck `CLOSE-WAIT` by killing only one side of a netcat TCP session; observe with `ss -tan`
5. Note `TIME-WAIT` count after many short connections (`ss -tan state time-wait | wc -l`)

## TCP reliability is a byte-stream service

TCP numbers bytes, not application messages. If a segment starts at sequence 1001 and contains 500 bytes, the next in-order byte begins at 1501; an ACK of 1501 means the receiver has accepted all preceding bytes in sequence. SYN and FIN each consume one sequence number. Sequence values wrap modulo 2³². An ACK confirms transport receipt, not that the receiving application processed or stored the data. TCP preserves byte order but does not preserve `write()` boundaries: an application must frame its own messages. See [RFC 9293](https://www.rfc-editor.org/rfc/rfc9293.html).

The receiver advertises a **receive window** for available buffering. The sender also maintains a **congestion window**, reflecting its estimate of what the network can sustain. The effective amount of unacknowledged data is constrained by both, along with implementation and application behavior. Retransmission can follow a timer or loss inference; duplicate ACKs, selective acknowledgments, and modern loss-recovery algorithms help the sender identify missing data. Loss is not the only cause of a stalled application: a zero receive window, congestion, server processing, DNS, or policy can all matter.

### Read a handshake and a failure

A SYN proposes an initial sequence number and may carry options such as MSS, window scaling, and SACK support. The SYN-ACK acknowledges that SYN and supplies the peer's initial sequence number; the final ACK completes the normal handshake. A listener can exist while a firewall drops SYNs; a reset may indicate a closed port or a device actively rejecting traffic. A handshake proves that a TCP connection was established at that point, not that TLS, HTTP, or the application request succeeded.

FIN closes one direction of the byte stream; the peer may still send in the other direction. RST aborts a connection. TIME-WAIT supports safe connection closure and limits confusion with delayed packets; its presence alone is not a fault. UDP preserves datagram boundaries but provides no delivery, ordering, or duplicate suppression guarantee. Applications using UDP must handle their own requirements, including congestion behavior.

**Try it:** capture a TCP connection with `tcpdump -ni eth1 -nn -S 'tcp port 8080'`. Identify the SYN, SYN-ACK, final ACK, a data segment, and an ACK. With absolute sequence numbers shown by `-S`, calculate the next expected byte. Compare capture points if offload or retransmission makes the trace surprising.


## How TCP estimates time, capacity, and loss

An RTT sample measures the interval between sending data and receiving an acknowledgment that covers it. That interval includes both directions, receiver behavior, and queueing; it is not a direct measurement of a single link's propagation delay. TCP maintains smoothed RTT and variation estimates to set a retransmission timeout. A sudden queue can increase RTT variation even when the physical distance is unchanged. When an acknowledgment is missing, the sender cannot immediately distinguish a lost data segment, a lost ACK, reordering, and a slow path.

Consider bytes 1001–2000 sent in one segment and 2001–3000 in the next. If the first segment is missing and the second arrives, a cumulative ACK can continue to request byte 1001. With selective acknowledgment negotiated, the receiver can also report the later byte range it has received, helping the sender avoid retransmitting data unnecessarily. A timer expiration can trigger retransmission; implementations can also infer loss from subsequent acknowledgments. The retransmission timer is backed off after expiry. See [RFC 6298](https://www.rfc-editor.org/rfc/rfc6298.html) and [RFC 9293](https://www.rfc-editor.org/rfc/rfc9293.html).

### Bandwidth-delay product and the windows

At 100 Mb/s with 40 ms RTT, the bandwidth-delay product is approximately `100,000,000 × 0.040 / 8 = 500,000 bytes`. Roughly that much data must be in flight to fill an otherwise uncongested path at that rate. If the permitted flight size were only 64,000 bytes, a rough window/RTT upper bound would be about 12.8 Mb/s, before other limits. This is a teaching estimate, not a promise of throughput: congestion, packet loss, receiver processing, application pacing, and protocol overhead also matter.

The advertised receive window reflects receiver capacity; the sender's congestion window limits traffic in response to network conditions. Window scaling, negotiated during the handshake, permits advertised windows larger than the unscaled 16-bit field. A zero receive window points toward receiver-side buffering or consumption, whereas a small congestion window concerns sender behavior and inferred path conditions. Use `ss -tin` on Linux to inspect available TCP statistics, but field names and support depend on the kernel; correlate them with captures and application timing.

**Check yourself:** if a receiver acknowledges through byte 2000 but has not yet received 2001–3000, the next cumulative ACK is 2001. An ACK is an endpoint's claim about bytes accepted in sequence, not proof of application processing or disk persistence.


Use [the short-read lab](../09-lab-workbook/69-tcp-and-udp-short-reads.md) to account for the unread bytes after the same receiver-buffer limit on TCP and UDP.

## Checkpoint

A client opens HTTPS to a server. Name protocol numbers/fields for: Ethernet type, IP protocol, TCP ports (client ephemeral + 443), and where TLS sits.

## Next

- Deep dive: [Small Writes in TCP: Nagle's Algorithm, Delayed ACKs, and the 40 ms Stall](../08-transport-and-applications/09b-tcp-nagle-and-delayed-ack.md)
- [Common Application Protocols](10-common-application-protocols.md)

## Practice: reason from the trace

A client sends 100 bytes starting at sequence 4001. The server receives all of them and returns `ACK 4101`. What has been acknowledged? If the application wrote those 100 bytes in two calls, can you infer that from the wire? If the ACK arrives but the application displays no response, which layer is proven to have made progress?

The ACK covers bytes 4001 through 4100. It says nothing about how the sending application divided its writes, and it does not prove that the receiving application processed the request. It does show that the remote TCP endpoint acknowledged those bytes. Continue by checking the application protocol and server behavior.

A socket is the operating system interface that lets an application send and receive data through a transport protocol. For TCP, a connection is identified by its local and remote addresses and ports; UDP sockets can exchange datagrams without establishing the same connection state. When debugging an application, distinguish the socket API, the transport connection, and the application protocol carried inside it. The [socket overview](https://soykot2910.medium.com/understanding-sockets-the-backbone-of-network-communication-39af33b7303f) introduces this relationship.
