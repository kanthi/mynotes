---
title: '12. SACK and Timestamps'
---

# 12. SACK and Timestamps

Cumulative ACKs alone have a painful blind spot: if 3 packets are dropped out of a 100-packet window, NewReno can only learn about **one** missing packet per RTT—taking 3 full round trips (or an RTO timeout) to recover. Two RFC extensions fix this and unlock high-speed links: **Selective Acknowledgment (SACK)** and **TCP Timestamps** ([RFC 7323](https://www.rfc-editor.org/info/rfc7323/)).

## Selective Acknowledgment (SACK, RFC 2018)

When both sides advertise `SACK Permitted` (option kind `4`) in the handshake, the receiver attaches up to 3–4 `(left_edge, right_edge)` SACK blocks (option kind `5`, 8 bytes per block) to every duplicate ACK describing the **exact out-of-order byte ranges** already sitting in its reassembly buffer.

The sender uses those blocks to mark individual in-flight segments as `sacked = true` and retransmit **only the holes** in a single RTT:

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SackBlock {
    pub left: u32,  // Inclusive start seq
    pub right: u32, // Exclusive end seq
}

pub struct InFlightSegment {
    pub seq: u32,
    pub len: u32,
    pub sacked: bool,
    pub retransmitted: bool,
}

/// Mark every in-flight segment completely covered by any SACK block.
pub fn apply_sack_blocks(in_flight: &mut [InFlightSegment], blocks: &[SackBlock]) {
    for seg in in_flight.iter_mut() {
        let seg_end = seg.seq.wrapping_add(seg.len);
        for b in blocks {
            let left_ok = (seg.seq.wrapping_sub(b.left) as i32) >= 0;
            let right_ok = (seg_end.wrapping_sub(b.right) as i32) <= 0;
            if left_ok && right_ok {
                seg.sacked = true;
                break;
            }
        }
    }
}
```

## TCP Timestamps (TSval / TSecr, RFC 7323)

The 10-byte Timestamp option (kind `8`, length `10`) carries two `u32` fields:
- **`TSval`**: Sender's current monotonic millisecond clock when transmitting the segment.
- **`TSecr`**: Echo of the most recent `TSval` received from the peer.

Timestamps deliver two huge wins at once:
1. **Exact RTT on every ACK (lifting Karn's ambiguity)**: Even if a segment was retransmitted, `now_ms.wrapping_sub(ack.tsecr)` gives the exact round-trip time of whichever copy triggered the ACK!
2. **PAWS (Protection Against Wrapped Sequence Numbers)**: Drop any segment with `TSval < ts_recent` (modulo $2^{32}$), preventing wrapped old packets on 10–100 Gbps links from corrupting active streams.

Note that the 12-byte Timestamp option (10 bytes + 2 NOP padding bytes) reduces your effective per-segment MSS by 12 bytes (e.g., `1460 -> 1448` bytes on a 1500-byte Ethernet MTU).

## Reference materials

- [RFC 7323 — TCP Extensions for High Performance (Timestamps & PAWS)](https://www.rfc-editor.org/info/rfc7323/)
- [IETF RFCs about TCP (RFC 2018 SACK & RFC 6675)](https://www.rfc-editor.org/subjects/tcp/)
