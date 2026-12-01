---
title: '7. Sequence Numbers'
---

# 7. Sequence Numbers

Every byte sent over a TCP connection has a 32-bit sequence number (`u32`). On a 10 Gbps link, a 32-bit counter wraps around $2^{32} \approx 4.29\text{ GB}$ in **3.4 seconds**. If you compare sequence numbers with `<` or `>` directly, every long-lived connection will stall or corrupt data the moment `seq` crosses `0xFFFF_FFFF` back to `0`.

![TCP send sequence space showing SND.UNA, SND.NXT, usable window, SACK blocks, RTT/RTO estimation, and AIMD slow start plus congestion avoidance](../../images/diagram-rust-tcpip-sliding-window-congestion.svg)

## Modular 32-bit sequence arithmetic (`SeqNum` newtype)

Wrap `u32` in a zero-cost newtype `SeqNum(u32)` (see [the newtype pattern](../10-generics-and-traits/05f-newtype-pattern.md)) and define comparisons using signed two's-complement wrapping subtraction: `a` is before `b` iff `(a.wrapping_sub(b) as i32) < 0`. This holds unambiguously as long as the window size stays strictly less than $2^{31}$ bytes (2 GiB).

```rust
use std::ops::{Add, Sub};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct SeqNum(pub u32);

impl SeqNum {
    #[inline]
    pub fn lt(self, other: Self) -> bool {
        (self.0.wrapping_sub(other.0) as i32) < 0
    }

    #[inline]
    pub fn le(self, other: Self) -> bool {
        (self.0.wrapping_sub(other.0) as i32) <= 0
    }

    #[inline]
    pub fn gt(self, other: Self) -> bool {
        (self.0.wrapping_sub(other.0) as i32) > 0
    }

    #[inline]
    pub fn ge(self, other: Self) -> bool {
        (self.0.wrapping_sub(other.0) as i32) >= 0
    }

    /// True if `self` lies in the half-open interval `[start, end)` modulo 2^32.
    #[inline]
    pub fn in_range(self, start: Self, end: Self) -> bool {
        self.ge(start) && self.lt(end)
    }
}

impl Add<u32> for SeqNum {
    type Output = Self;
    fn add(self, rhs: u32) -> Self { Self(self.0.wrapping_add(rhs)) }
}

impl Sub<SeqNum> for SeqNum {
    type Output = i32;
    fn sub(self, rhs: SeqNum) -> i32 { self.0.wrapping_sub(rhs.0) as i32 }
}
```

## Cryptographic Initial Sequence Numbers (ISN)

Never start connections at `seq = 0` or a predictable global counter—an off-path attacker who can guess your ISN can inject spoofed `RST` or forged data segments. Follow RFC 6528 / [RFC 9293](https://www.rfc-editor.org/info/rfc9293/):

$$\text{ISN} = M + F(\text{local\_ip}, \text{local\_port}, \text{remote\_ip}, \text{remote\_port}, \text{secret\_key})$$

where $M$ is a monotonic 4-microsecond timer (wrapping every ~4.55 hours) and $F$ is a keyed hash (such as SipHash-2-4 with a boot-time random key). This makes ISNs unpredictable to off-path attackers while still advancing monotonically for identical 4-tuples to avoid colliding with old segments from `TIME_WAIT`.

## Protection Against Wrapped Sequence Numbers (PAWS)

At 10 Gbps+, a delayed segment from 5 seconds ago can reappear with the exact same `u32` sequence number inside the current window! Negotiating **TCP Timestamps** ([RFC 7323](https://www.rfc-editor.org/info/rfc7323/)) lets the receiver drop any segment whose `TSval` is older than `TS.Recent` (using the same signed modular `u32` comparison)—turning 32-bit sequence wrap into a non-issue.

## Reference materials

- [RFC 9293 — Transmission Control Protocol (Sequence Number Space & ISN)](https://www.rfc-editor.org/info/rfc9293/)
- [RFC 7323 — PAWS (Protection Against Wrapped Sequence Numbers)](https://www.rfc-editor.org/info/rfc7323/)
- [The newtype pattern in Rust](../10-generics-and-traits/05f-newtype-pattern.md)
