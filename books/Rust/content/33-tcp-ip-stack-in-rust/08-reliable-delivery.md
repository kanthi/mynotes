---
title: '8. Reliable Delivery'
---

# 8. Reliable Delivery

IP makes zero promises: packets are dropped, duplicated, and reordered. TCP builds a reliable, ordered byte stream on top of IP using three cooperating structures: an **out-of-order receive reassembly buffer**, an **in-flight send retransmission queue**, and an **adaptive Retransmission Timeout (RTO)** estimator ([RFC 6298](https://www.rfc-editor.org/info/rfc6298/)).

## Receiver: Out-of-order reassembly queue

When a segment arrives with `seg_seq == rcv_nxt`, deliver its bytes directly to the application ring buffer and advance `rcv_nxt`. When `seg_seq > rcv_nxt` (inside the receive window), store it in a bounded `BTreeMap<u32, Vec<u8>>` (or interval tree) and trim overlapping bytes. Whenever `rcv_nxt` advances, drain any contiguous buffered segments immediately.

> [!CAUTION]
> Always cap the total bytes stored in the out-of-order reassembly queue (e.g., to `rcv_wnd`). Without a cap, an attacker can send 1-byte segments separated by 1-byte gaps to trigger massive heap overhead.

## Sender: Jacobson/Karels RTT estimator and Karn's algorithm

A fixed timeout (like 1 second) is catastrophic: too long wastes seconds on a 1 ms LAN, while too short causes spurious retransmission storms on a 200 ms WAN. [RFC 6298](https://www.rfc-editor.org/info/rfc6298/) tracks smoothed RTT (`srtt`) and variance (`rttvar`) using integer or millisecond arithmetic:

```rust
#[derive(Debug, Clone, Copy)]
pub struct RttEstimator {
    srtt_ms: Option<f64>,
    rttvar_ms: f64,
    rto_ms: u64,
}

impl RttEstimator {
    pub const MIN_RTO_MS: u64 = 200;
    pub const MAX_RTO_MS: u64 = 60_000;

    pub fn new() -> Self {
        Self { srtt_ms: None, rttvar_ms: 0.0, rto_ms: 1_000 } // RFC 6298 initial RTO = 1s
    }

    /// Update SRTT/RTTVAR from an unambiguous RTT sample (Karn's rule: never pass
    /// samples from retransmitted segments unless TCP Timestamps are enabled).
    pub fn observe(&mut self, sample_ms: u64) {
        let r = sample_ms as f64;
        match self.srtt_ms {
            None => {
                self.srtt_ms = Some(r);
                self.rttvar_ms = r / 2.0;
            }
            Some(srtt) => {
                // beta = 1/4, alpha = 1/8
                self.rttvar_ms = 0.75 * self.rttvar_ms + 0.25 * (srtt - r).abs();
                self.srtt_ms = Some(0.875 * srtt + 0.125 * r);
            }
        }
        let rto = (self.srtt_ms.unwrap() + (4.0 * self.rttvar_ms).max(10.0)) as u64;
        self.rto_ms = rto.clamp(Self::MIN_RTO_MS, Self::MAX_RTO_MS);
    }

    pub fn on_timeout(&mut self) {
        // Exponential backoff on consecutive timeouts (Karn + RFC 6298).
        self.rto_ms = (self.rto_ms.saturating_mul(2)).min(Self::MAX_RTO_MS);
    }

    pub fn rto_ms(&self) -> u64 {
        self.rto_ms
    }
}
```

### Karn's algorithm

If you retransmit segment #42 and an ACK arrives 30 ms later, you **cannot tell** whether that ACK is for the original transmission (RTT = 1,030 ms) or the retransmission (RTT = 30 ms). **Karn's rule** forbids feeding ambiguous retransmitted segments into `observe()`—a limitation we lift in [Chapter 12: SACK and timestamps](12-sack-and-timestamps.md).

## Reference materials

- [RFC 6298 — Computing TCP's Retransmission Timer](https://www.rfc-editor.org/info/rfc6298/)
- [RFC 9293 — Transmission Control Protocol](https://www.rfc-editor.org/info/rfc9293/)
