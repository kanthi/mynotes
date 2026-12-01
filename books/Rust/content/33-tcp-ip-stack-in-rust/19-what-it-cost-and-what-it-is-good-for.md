---
title: '19. What It Cost and What It Is Good For'
---

# 19. What It Cost and What It Is Good For

Now that `rginx` serves HTTP/1.1 over your own Ethernet, ARP, IPv4, ICMP, UDP, and TCP stack on `AF_XDP` across multiple pinned cores, step back and audit the **engineering bill** honestly. Kernel bypass is a sharp scalpel, not a default architecture.

## What it actually cost

| Dimension | Kernel TCP (`epoll` / `io_uring`) | Your Userspace Rust TCP + `AF_XDP` |
|-----------|-----------------------------------|-------------------------------------|
| **Lines of code to maintain** | 0 (owned by Linux kernel team) | ~4,000–15,000 LoC of subtle state machines |
| **p99 latency (LAN 64B RPC)** | ~25–60 µs | **~4–12 µs** (zero syscall + zero `sk_buff`) |
| **Throughput per core** | ~1–2 Mpps | **~8–14 Mpps** (zero-copy UMEM + RSS) |
| **Observability & tooling** | `ss`, `netstat`, `tcpdump`, `iptables`, `nftables` work out of the box | You must build your own counters, PCAP tap, and firewall rules |
| **RFC edge cases & CVEs** | Patched automatically via OS updates | You own every new TCP CVE, ECN/BBR update, and IPv6/NAT quirk |
| **CPU usage when idle** | Near 0% (interrupt-driven) | Busy-polling burns 100% of pinned cores unless hybrid `poll()` wakeup is tuned |

## When a userspace stack is genuinely worth it

Build or adopt a userspace stack (your own, `smoltcp`, DPDK/F-Stack, or `AF_XDP` L4 proxies) when:
- **Hard sub-10 µs tail latency** directly moves revenue or safety (electronic trading gateways, real-time telemetry, industrial control).
- **Line-rate 40–400 Gbps packet processing** (DDoS scrubbers, L4 load balancers, NAT64/VPN concentrators) where `sk_buff` allocation is the primary CPU bottleneck.
- **Bare-metal / `no_std` embedded devices** (see [Embedded Rust](../22-embedded-rust/01-understanding-no-std.md)) where there is no Linux kernel at all.
- **Deterministic simulation testing** of distributed systems (replaying entire clusters over a virtual wire with a fake clock).

## When to stay in the Linux kernel

For standard microservices, APIs, databases, and SaaS backends, **keep the Linux kernel TCP stack** and optimize with `io_uring`, `SO_REUSEPORT`, `TCP_NODELAY`, `MSG_ZEROCOPY`, and clean application-level batching. Even if you never deploy your own stack to production, having built one from raw Ethernet frames to `AF_XDP` means `TIME_WAIT`, `CLOSE_WAIT`, `cwnd`, SACK holes, and RSS queue skew will never be mysterious black boxes again.

## Reference materials

- [Where Rust shines](../24-conclusion/02-where-rust-shines.md)
- [Profiling, zero-copy, and deployment](../30-observability-and-sre/02-profiling-zero-copy-and-deployment.md)
- [Linux Kernel Documentation — AF_XDP](https://docs.kernel.org/networking/af_xdp.html)
