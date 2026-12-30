---
title: Intro
---

# Intro

**Transport Internals (TCP, UDP, QUIC)** — Deep dive into host and kernel transport mechanics: TCP states, Nagle's algorithm and delayed ACKs, TCP Fast Open, `TIME-WAIT`, `MSG_ZEROCOPY`, `SO_REUSEPORT`, Multipath TCP, CUBIC/BBR congestion control, SACK/RACK/TLP loss recovery, UDP batching/GSO/GRO, QUIC v2, QUIC loss recovery, and Happy Eyeballs.

## How to use this part

Start with [QUIC Version 2 and Compatible Version Negotiation](06-quic-v2-and-version-negotiation.md) and [TCP States, Reproduced](09a-tcp-states-lab.md), then explore congestion, buffers, and Linux socket tuning. For a missing sensor report, start with [UDP delivery accounting](09p-udp-delivery-accounting.md). Related tracks live in [TLS, PKI, and Cryptographic Protocols](../08-tls-pki/index.md) and [HTTP, Proxies, and Traffic Delivery](../08-http-proxies/index.md).

## Chapters in this part

| Chapter | File |
|---------|------|
| [QUIC Version 2 and Compatible Version Negotiation](06-quic-v2-and-version-negotiation.md) | `06-quic-v2-and-version-negotiation.md` |
| [QUIC Loss Recovery: Packet Threshold, Time Threshold and PTO (RFC 9002)](06b-quic-loss-recovery.md) | `06b-quic-loss-recovery.md` |
| [Happy Eyeballs: Racing IPv6 and IPv4 (RFC 8305 and the v3 Draft)](07-happy-eyeballs-v2-v3.md) | `07-happy-eyeballs-v2-v3.md` |
| [TCP States, Reproduced: A Two-Namespace Lab](09a-tcp-states-lab.md) | `09a-tcp-states-lab.md` |
| [Small Writes in TCP: Nagle's Algorithm, Delayed ACKs, and the 40 ms Stall](09b-tcp-nagle-and-delayed-ack.md) | `09b-tcp-nagle-and-delayed-ack.md` |
| [TCP Fast Open](09c-tcp-fast-open.md) | `09c-tcp-fast-open.md` |
| [TIME-WAIT on Linux: What the Timers Really Do](09d-tcp-time-wait.md) | `09d-tcp-time-wait.md` |
| [Zero-Copy Sends with MSG_ZEROCOPY: Completions, Deferred Copies, and When It Loses](09e-msg-zerocopy-sends.md) | `09e-msg-zerocopy-sends.md` |
| [SO_REUSEPORT: Many Listeners on One Port](09f-so-reuseport-listener-groups.md) | `09f-so-reuseport-listener-groups.md` |
| [Multipath TCP: Subflows, Path Managers and a Rootless Lab](09g-multipath-tcp-subflows-lab.md) | `09g-multipath-tcp-subflows-lab.md` |
| [TCP Congestion Control: CUBIC, Reno and BBR](09h-tcp-congestion-cubic-bbr.md) | `09h-tcp-congestion-cubic-bbr.md` |
| [Where the Microseconds Go: Timestamping One UDP Datagram Through the Linux Stack](09i-udp-latency-budget-timestamping.md) | `09i-udp-latency-budget-timestamping.md` |
| [Dead Peers and Silent Paths: TCP Keepalive, TCP_USER_TIMEOUT and tcp_retries2](09j-tcp-dead-peer-detection.md) | `09j-tcp-dead-peer-detection.md` |
| [TCP Loss Recovery on Linux: RTO, Fast Retransmit, SACK, RACK and Tail Loss Probes](09k-tcp-loss-recovery-sack-rack-tlp.md) | `09k-tcp-loss-recovery-sack-rack-tlp.md` |
| [TCP Windows, Buffers and the Bandwidth-Delay Product: Autotuning, Buffer Caps and Unsent-Data Latency](09l-tcp-windows-buffers-bdp.md) | `09l-tcp-windows-buffers-bdp.md` |
| [Batching UDP on Linux: sendmmsg, recvmmsg, UDP GSO and GRO](09m-udp-batching-mmsg-gso-gro.md) | `09m-udp-batching-mmsg-gso-gro.md` |
| [Choosing a Source Port: connect(), bind() and the Ephemeral Range](09n-source-port-selection-ephemeral-range.md) | `09n-source-port-selection-ephemeral-range.md` |
| [Blind Resets and Challenge ACKs: RFC 5961 on Linux](09o-tcp-rfc5961-challenge-acks.md) | `09o-tcp-rfc5961-challenge-acks.md` |
| [Where Did the UDP Records Go?](09p-udp-delivery-accounting.md) | `09p-udp-delivery-accounting.md` |
