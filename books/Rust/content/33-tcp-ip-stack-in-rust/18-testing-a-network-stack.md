---
title: '18. Testing a Network Stack'
---

# 18. Testing a Network Stack

Testing a TCP/IP stack over real sockets with `thread::sleep` is slow, flaky, and misses the hardest bugs (sequence wrap, simultaneous close, 3rd-duplicate-ACK SACK recovery, 2MSL expiry). Because our core stack is **sans-IO**, we can test **100% of our protocol logic deterministically in milliseconds** using a seeded virtual wire and fake monotonic clock!

## The deterministic virtual-wire simulator

Connect `Stack A` (client) and `Stack B` (server) through a `VirtualWire` that schedules every emitted Ethernet frame in a `BinaryHeap` ordered by delivery timestamp `deliver_at_ms`. With a seeded PRNG, the wire injects:
- Configurable **packet loss** (e.g., 5% random drop, or drop exact packet #7).
- **Reordering and jitter** (random delay in `[min_ms, max_ms]`).
- **Duplication** (deliver the same frame twice).
- **PCAP recording** so any failing seed dumps `failure_<seed>.pcap` for instant inspection in Wireshark.

```rust
use std::cmp::Reverse;
use std::collections::BinaryHeap;

#[derive(Eq, PartialEq)]
pub struct InFlightFrame {
    pub deliver_at_ms: u64,
    pub seq_tiebreak: u64,
    pub to_server: bool,
    pub bytes: Vec<u8>,
}

impl Ord for InFlightFrame {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        (self.deliver_at_ms, self.seq_tiebreak).cmp(&(other.deliver_at_ms, other.seq_tiebreak))
    }
}
impl PartialOrd for InFlightFrame {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> { Some(self.cmp(other)) }
}

pub struct VirtualWire {
    pub now_ms: u64,
    next_id: u64,
    queue: BinaryHeap<Reverse<InFlightFrame>>,
}

impl VirtualWire {
    pub fn new() -> Self {
        Self { now_ms: 0, next_id: 0, queue: BinaryHeap::new() }
    }

    pub fn send(&mut self, to_server: bool, delay_ms: u64, bytes: Vec<u8>) {
        self.next_id += 1;
        self.queue.push(Reverse(InFlightFrame {
            deliver_at_ms: self.now_ms + delay_ms,
            seq_tiebreak: self.next_id,
            to_server,
            bytes,
        }));
    }

    pub fn pop_due(&mut self) -> Option<InFlightFrame> {
        let next = self.queue.peek()?;
        if next.0.deliver_at_ms <= self.now_ms {
            Some(self.queue.pop().unwrap().0)
        } else {
            None
        }
    }
}
```

## Three-layer verification pyramid

1. **Deterministic virtual-wire unit tests**: Transfer 10 MB under 10% loss + 20% reordering + 5% duplication starting at `ISN = 0xFFFF_F000` (forcing immediate 32-bit sequence wrap!) and assert SHA-256 byte-for-byte equality in `< 50 ms` of wall time.
2. **Differential & `packetdrill` tests**: Run scripted packet sequences (half-close, simultaneous open, challenge-ACK `RST`, SACK holes) against both Linux and your Rust stack to verify RFC compliance.
3. **Continuous fuzzing (`cargo-fuzz`)**: Feed millions of random byte slices into `EthFrame::parse`, `Ipv4Packet::parse`, `UdpDatagram::parse`, and `parse_tcp_options` to prove **zero panics, zero infinite loops, and zero OOMs** on adversarial input.

## Reference materials

- [Unit tests, integration tests, and doctests](../18-testing-and-deployment/01-unit-tests-integration-tests-and-doctests.md)
- [Benchmarking with Criterion](../18-testing-and-deployment/02-benchmarking-with-criterion.md)
- [Sans-IO protocol design](../16-async-await/05c-sans-io-protocol-design.md)
