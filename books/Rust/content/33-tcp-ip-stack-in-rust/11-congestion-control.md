---
title: '11. Congestion Control'
---

# 11. Congestion Control

Flow control (`rwnd`) protects the **receiver**; congestion control (`cwnd`) protects the **network**—the shared routers and switch buffers sitting between you and your peer. At any instant, your sender's effective ceiling is $\min(\text{rwnd}, \text{cwnd})$. Without congestion control, competing flows fill router queues until every packet drops (congestion collapse).

![TCP send sequence space showing SND.UNA, SND.NXT, usable window, SACK blocks, RTT/RTO estimation, and AIMD slow start plus congestion avoidance](../../images/diagram-rust-tcpip-sliding-window-congestion.svg)

## Reno / NewReno AIMD (RFC 5681)

Classic TCP congestion control operates in three phases:
1. **Slow Start (`cwnd < ssthresh`)**: Begin at Initial Window `IW = 10 * MSS` (RFC 6928). For every newly acknowledged byte `acked`, grow `cwnd += acked.min(MSS)`—doubling `cwnd` every RTT until hitting `ssthresh` or the first loss.
2. **Congestion Avoidance (`cwnd >= ssthresh`)**: Probe bandwidth linearly (**Additive Increase**): increase `cwnd` by roughly `1 * MSS` per full RTT (`cwnd += (MSS * acked) / cwnd`).
3. **Loss Response (Multiplicative Decrease)**:
   - **3 Duplicate ACKs (Fast Retransmit + Fast Recovery)**: Packet loss occurred, yet packets are still flowing through the pipe. Set `ssthresh = max(cwnd / 2, 2 * MSS)`, `cwnd = ssthresh`, and immediately retransmit the missing segment without waiting for RTO.
   - **RTO Timeout (Severe Congestion)**: The pipe drained completely. Set `ssthresh = max(cwnd / 2, 2 * MSS)` and collapse `cwnd = 1 * MSS`, re-entering Slow Start.

## Rust implementation: Pluggable `CongestionControl` trait

Keep congestion control behind a trait so you can start with NewReno and later swap in CUBIC or BBR without touching your TCP state machine:

```rust
pub trait CongestionControl {
    fn cwnd(&self) -> u32;
    fn on_ack(&mut self, acked_bytes: u32, rtt_ms: Option<u64>);
    fn on_fast_retransmit(&mut self);
    fn on_timeout(&mut self);
}

#[derive(Debug, Clone)]
pub struct NewReno {
    mss: u32,
    cwnd: u32,
    ssthresh: u32,
    in_recovery: bool,
}

impl NewReno {
    pub fn new(mss: u32) -> Self {
        Self {
            mss,
            cwnd: 10 * mss, // RFC 6928 IW10
            ssthresh: u32::MAX,
            in_recovery: false,
        }
    }
}

impl CongestionControl for NewReno {
    fn cwnd(&self) -> u32 { self.cwnd }

    fn on_ack(&mut self, acked_bytes: u32, _rtt_ms: Option<u64>) {
        if self.in_recovery {
            self.in_recovery = false;
        }
        if self.cwnd < self.ssthresh {
            // Slow Start: exponential growth
            self.cwnd = self.cwnd.saturating_add(acked_bytes.min(self.mss));
        } else {
            // Congestion Avoidance: ~1 MSS per RTT
            let inc = ((self.mss as u64 * acked_bytes as u64) / self.cwnd.max(1) as u64).max(1) as u32;
            self.cwnd = self.cwnd.saturating_add(inc);
        }
    }

    fn on_fast_retransmit(&mut self) {
        if !self.in_recovery {
            self.ssthresh = (self.cwnd / 2).max(2 * self.mss);
            self.cwnd = self.ssthresh;
            self.in_recovery = true;
        }
    }

    fn on_timeout(&mut self) {
        self.ssthresh = (self.cwnd / 2).max(2 * self.mss);
        self.cwnd = self.mss;
        self.in_recovery = false;
    }
}
```

## Reference materials

- [IETF RFCs about Congestion Control (RFC 5681)](https://www.rfc-editor.org/subjects/congestion-control/)
- [RFC 9002 — Loss Detection and Congestion Control](https://www.rfc-editor.org/info/rfc9002/)
