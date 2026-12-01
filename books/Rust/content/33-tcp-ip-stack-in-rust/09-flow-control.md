---
title: '9. Flow Control'
---

# 9. Flow Control

Reliability guarantees bytes arrive; **flow control** guarantees a fast sender never overflows a slow receiver's application buffer. Every TCP header advertises `rwnd` (the free bytes remaining in the receiver's ring buffer), and the sender must keep unacknowledged bytes in flight bounded by `snd_nxt - snd_una <= peer_rwnd`.

## Window scaling (RFC 7323)

TCP's header allocates only 16 bits to the window field—capping an unscaled window at **65,535 bytes**. On a 1 Gbps path with 50 ms RTT, the Bandwidth-Delay Product (BDP) is:

$$\text{BDP} = 1\text{ Gbps} \times 0.05\text{ s} = 6.25\text{ MB}$$

Without **Window Scaling** ([RFC 7323](https://www.rfc-editor.org/info/rfc7323/)), throughput is crippled to $65\text{ KB} / 0.05\text{ s} \approx 10.5\text{ Mbps}$—1% of the link! By negotiating a shift count $S \in [0, 14]$ in the `SYN` and `SYN-ACK`, every subsequent advertised window is shifted left by $S$ (`effective_rwnd = (hdr.window as u32) << peer_wscale`), expanding the maximum window to **1 GiB**.

## Zero-window probing (persist timer)

If the receiver's application stops calling `read()`, its buffer fills and it advertises `rwnd = 0`. The sender halts transmission. Later, when the application drains the buffer, the receiver sends a pure `ACK` advertising `rwnd = 32768`. **What if that window-update ACK is lost?** Pure ACKs are never retransmitted—both sides would deadlock forever!

The solution is the **persist timer**: while `peer_rwnd == 0` and outbound data is queued, the sender periodically transmits a 1-byte **Zero-Window Probe (ZWP)** with exponential backoff (1s -> 2s -> ... -> 60s). The receiver must ACK every probe with its current `rwnd`, breaking the deadlock.

## Preventing Silly Window Syndrome (Clark's algorithm)

If a slow application reads 1 byte at a time and the receiver immediately advertises `rwnd = 1`, the sender transmits 41-byte IP+TCP packets carrying 1 byte of payload (**Silly Window Syndrome**). Implement **Clark's receiver rule**: advertise `rwnd = 0` until the free space reaches at least `min(MSS, buffer_capacity / 2)`.

```rust
pub struct RecvWindow {
    capacity: u32,
    buffered: u32,
    mss: u32,
    wscale: u8,
}

impl RecvWindow {
    pub fn advertised_bytes(&self) -> u32 {
        let free = self.capacity.saturating_sub(self.buffered);
        // Clark's rule: avoid advertising tiny slivers that cause Silly Window Syndrome.
        if free < self.mss.min(self.capacity / 2) {
            0
        } else {
            free
        }
    }

    pub fn wire_field(&self) -> u16 {
        (self.advertised_bytes() >> self.wscale).min(u16::MAX as u32) as u16
    }
}
```

## Reference materials

- [RFC 7323 — TCP Window Scale Option](https://www.rfc-editor.org/info/rfc7323/)
- [RFC 1122 — Silly Window Syndrome Avoidance](https://www.rfc-editor.org/rfc/rfc1122)
