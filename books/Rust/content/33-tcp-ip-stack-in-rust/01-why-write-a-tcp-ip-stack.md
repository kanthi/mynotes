---
title: '1. Why Write a TCP/IP Stack'
---

# 1. Why Write a TCP/IP Stack

Every production Linux server ships with a battle-tested, 40-year-old TCP/IP stack in the kernel. Writing your own in Rust is rarely about replacing Linux for a standard web app—it is about **understanding the wire without abstractions** and learning the exact architecture behind modern kernel-bypass systems (Cloudflare's edge, HFT gateways, load balancers, and embedded `smoltcp` firmware).

![Userspace Rust TCP/IP stack architecture from TAP or AF_XDP device through Ethernet/ARP, IPv4/ICMP, UDP and TCP state machines, custom async executor, and rginx HTTP server](../../images/diagram-rust-tcpip-architecture.svg)

## What the kernel hides (and what it costs)

When you call `TcpStream::read` in standard Rust, a single packet traverses:
1. NIC DMA into a kernel ring buffer + hardware IRQ / NAPI softirq.
2. `sk_buff` allocation, netfilter/iptables hooks, routing table lookup, and TCP state machine under socket locks.
3. Syscall boundary crossing (`epoll_wait` + `read`) copying bytes from kernel space to userspace.

For 99% of services, that cost is negligible (~5–15 µs) and buys you decades of security patches and interoperability. At **millions of packets per second (Mpps)** or **sub-10 µs tail latency**, however, `sk_buff` allocations, cross-core lock contention, and syscalls dominate CPU profiles.

## Why Rust and sans-IO fit together

Writing a network stack in C invites buffer overreads, unaligned UB casts, and use-after-free bugs in reassembly queues. Rust gives us:
- **Zero-copy slice parsing** (`&[u8]` with `split_at_checked`) so malformed packets return `Err(ParseError)` instead of reading past the frame.
- **Typestate & enums** to encode the [RFC 9293](https://www.rfc-editor.org/info/rfc9293/) TCP state machine so illegal states are unrepresentable.
- **Sans-IO core design** (see [sans-IO protocol design](../16-async-await/05c-sans-io-protocol-design.md)): the protocol engine never performs syscalls or calls `Instant::now()`. Instead, it exposes three pure operations:

```rust
pub trait Device {
    /// Receive up to `max` raw Ethernet frames into the caller's scratch buffer.
    fn rx_batch(&mut self, frames: &mut [Vec<u8>]) -> std::io::Result<usize>;
    /// Transmit a raw Ethernet frame onto the wire.
    fn tx(&mut self, frame: &[u8]) -> std::io::Result<()>;
}

/// Core sans-IO step: feed one inbound frame + monotonic timestamp, emit outbound frames.
pub struct Stack {
    pub local_mac: [u8; 6],
    pub local_ip: [u8; 4],
}

impl Stack {
    pub fn on_frame(&mut self, now_ms: u64, rx: &[u8], tx_out: &mut Vec<Vec<u8>>) {
        let _ = (now_ms, rx, tx_out);
        // Chapters 3–12 fill in Ethernet -> ARP/IPv4 -> ICMP/UDP/TCP.
    }

    pub fn on_tick(&mut self, now_ms: u64, tx_out: &mut Vec<Vec<u8>>) {
        let _ = (now_ms, tx_out);
        // Drives ARP expiry, RTO retransmissions, zero-window probes, TIME_WAIT.
    }
}
```

## Cargo workspace layout

```text
rust-tcpip/
├── Cargo.toml
├── crates/
│   ├── wire/       # Zero-copy Ethernet, ARP, IPv4, ICMP, UDP, TCP parsers/encoders
│   ├── stack/      # Sans-IO state machines (ARP table, TCP TCBs, SACK, CC, SYN cookies)
│   ├── runtime/    # Single-threaded Future/Waker executor + timer wheel
│   ├── dev-tap/    # Linux TAP device backend for local lab development
│   ├── dev-xdp/    # AF_XDP zero-copy UMEM rings + eBPF XSKMAP redirector
│   └── rginx/      # Zero-allocation HTTP/1.1 server built on our stack
└── tests/          # Deterministic virtual-wire simulator + PCAP export
```

## Reference materials

- [RFC 9293 — Transmission Control Protocol (TCP)](https://www.rfc-editor.org/info/rfc9293/)
- [Sans-IO protocol design in Rust](../16-async-await/05c-sans-io-protocol-design.md)
- [TCP, UDP, and framing fundamentals](../26-networking-and-sockets/01-tcp-udp-and-framing.md)
