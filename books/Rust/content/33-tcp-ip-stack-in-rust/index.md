---
title: Intro
---

# Intro

This part is a hands-on systems project: **building a userspace TCP/IP stack in Rust from scratch**, starting from raw Ethernet frames on a Linux TAP device and progressing all the way to SACK, timestamps, a custom `Future` executor, zero-copy `AF_XDP` rings, share-nothing multi-core RSS, an HTTP/1.1 server (`rginx`), SYN-flood defence, and deterministic packet-level testing.

![Userspace Rust TCP/IP stack architecture from TAP or AF_XDP device through Ethernet/ARP, IPv4/ICMP, UDP and TCP state machines, custom async executor, and rginx HTTP server](../../images/diagram-rust-tcpip-architecture.svg)

## Chapter roadmap

| # | Chapter | What you build & learn |
|---|---------|------------------------|
| 1 | [Why write a TCP/IP stack](01-why-write-a-tcp-ip-stack.md) | Kernel-bypass trade-offs, sans-IO Rust architecture, workspace layout |
| 2 | [The lab](02-the-lab.md) | Linux network namespaces, `veth`/TAP devices, `tcpdump`/Wireshark capture |
| 3 | [Ethernet and ARP](03-ethernet-and-arp.md) | Zero-copy L2 frame parsing, ARP cache, pending-packet queues |
| 4 | [IPv4 and ICMP](04-ipv4-and-icmp.md) | RFC 1071 checksums, IPv4 header validation, ICMP Echo ("ping") |
| 5 | [UDP and a socket API](05-udp-and-a-socket-api.md) | Pseudo-header checksums, port demuxing, ergonomic Rust socket handles |
| 6 | [Opening a connection](06-opening-a-connection.md) | TCP 3-way handshake, `LISTEN`/`SYN_RCVD`/`SYN_SENT`, MSS & options |
| 7 | [Sequence numbers](07-sequence-numbers.md) | Wrapping `u32` modular arithmetic, ISN generation, PAWS |
| 8 | [Reliable delivery](08-reliable-delivery.md) | Reassembly queue, retransmission buffer, Jacobson/Karels RTO, Karn's rule |
| 9 | [Flow control](09-flow-control.md) | Receive window (`rwnd`), window scaling, zero-window probes, Silly Window Syndrome |
| 10 | [Closing](10-closing.md) | 4-way teardown, half-close, `TIME_WAIT` (2MSL), `RST` handling |
| 11 | [Congestion control](11-congestion-control.md) | Slow start, congestion avoidance (AIMD), fast retransmit & fast recovery |
| 12 | [SACK and timestamps](12-sack-and-timestamps.md) | Selective acknowledgment blocks, RTT per packet via TSval/TSecr |
| 13 | [An executor and real applications](13-an-executor-and-real-applications.md) | Single-threaded `Future`/`Waker` reactor bridging the sans-IO stack |
| 14 | [AF_XDP](14-af-xdp.md) | Zero-copy UMEM frame pools, Fill/RX/TX/Completion rings, eBPF `XSKMAP` |
| 15 | [Many cores](15-many-cores.md) | NIC RSS symmetric Toeplitz hashing, thread-per-core share-nothing state |
| 16 | [rginx](16-rginx.md) | Zero-allocation HTTP/1.1 server running directly on your Rust TCP stack |
| 17 | [Defence](17-defence.md) | Stateless SYN cookies (SipHash), bounded tables, parser hardening |
| 18 | [Testing a network stack](18-testing-a-network-stack.md) | Deterministic virtual wire, fake clock, packetdrill, `cargo-fuzz` |
| 19 | [What it cost and what it is good for](19-what-it-cost-and-what-it-is-good-for.md) | Latency/throughput benchmarks, maintenance burden, when to stay in the kernel |

## Prerequisites

Familiarity with Rust ownership, slices, `Result`, traits, and [sans-IO protocol design](../16-async-await/05c-sans-io-protocol-design.md). Every protocol layer is written as pure, deterministic Rust (`no_std`-friendly core) so it runs identically over a virtual-wire unit test, a Linux TAP device, or an `AF_XDP` zero-copy NIC queue.
