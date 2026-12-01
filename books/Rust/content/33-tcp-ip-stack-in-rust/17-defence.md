---
title: '17. Defence'
---

# 17. Defence

Exposing a custom TCP/IP stack to untrusted traffic means surviving **hostile packets**: SYN floods, spoofed resets, tiny-segment memory exhaustion, malformed TCP options, and slowloris connections. Because we wrote every line of the stack, we are also responsible for every line of its defence.

![Stateless SYN cookie defense against SYN floods paired with a deterministic virtual-wire packet simulator for testing loss, reordering, duplication, and fuzzing](../../images/diagram-rust-tcpip-defence-testing.svg)

## Stateless SYN cookies (RFC 4987)

In a classic **SYN flood** ([RFC 4987](https://www.rfc-editor.org/info/rfc4987/)), an attacker blasts millions of spoofed `SYN` packets and never sends the final `ACK`, exhausting the server's `SYN_RCVD` backlog table. **SYN cookies** eliminate all server-side state until the 3-way handshake completes:

1. On `SYN`, do **not** allocate a TCB. Encode the 5-bit time counter `t`, 3-bit quantized `mss_idx`, and a 24-bit keyed SipHash MAC of `(secret, 4-tuple, client_isn, t)` directly into the 32-bit server `ISN` of the `SYN-ACK`.
2. When the final `ACK` arrives with `ack_num = cookie + 1`, recompute the cookie for `t` and `t - 1` (allowing a 60–120s handshake window). If it matches, materialize the `TcpConn` straight into `ESTABLISHED`; if not, drop in $O(1)$ with zero allocations!

```rust
use std::hash::{Hash, Hasher};

const MSS_TABLE: [u16; 8] = [536, 1220, 1300, 1400, 1440, 1452, 1460, 8960];

pub fn encode_syn_cookie(
    secret: u64,
    four_tuple: ([u8; 4], u16, [u8; 4], u16),
    client_isn: u32,
    minute_counter: u32,
    mss: u16,
) -> u32 {
    let mss_idx = MSS_TABLE.iter().rposition(|&m| m <= mss).unwrap_or(0) as u32;
    let t = minute_counter & 0x1f; // 5-bit minute bucket
    let hash = keyed_mac24(secret, four_tuple, client_isn, t, mss_idx);
    (t << 27) | ((mss_idx & 0x7) << 24) | (hash & 0x00ff_ffff)
}

pub fn verify_syn_cookie(
    secret: u64,
    four_tuple: ([u8; 4], u16, [u8; 4], u16),
    client_isn: u32,
    now_minute: u32,
    acked_cookie: u32,
) -> Option<u16> {
    let t = (acked_cookie >> 27) & 0x1f;
    let mss_idx = (acked_cookie >> 24) & 0x7;
    let age = now_minute.wrapping_sub(t) & 0x1f;
    if age > 2 {
        return None; // Expired (> ~2 minutes)
    }
    let expected = keyed_mac24(secret, four_tuple, client_isn, t, mss_idx);
    if (acked_cookie & 0x00ff_ffff) == (expected & 0x00ff_ffff) {
        Some(MSS_TABLE[mss_idx as usize])
    } else {
        None
    }
}

fn keyed_mac24(secret: u64, tuple: ([u8; 4], u16, [u8; 4], u16), isn: u32, t: u32, mss_idx: u32) -> u32 {
    // Production note: use a cryptographic PRF such as SipHash-2-4 with a rotating 128-bit key.
    let mut h = std::collections::hash_map::DefaultHasher::new();
    (secret, tuple, isn, t, mss_idx).hash(&mut h);
    (h.finish() & 0x00ff_ffff) as u32
}
```

## Five mandatory hardening rules

1. **Zero-allocation drop path**: Malformed Ethernet/IPv4/TCP frames and invalid cookies must drop before any `Vec` or `Box` allocation.
2. **Bounded per-IP and global tables**: Cap active TCBs, ARP entries, out-of-order reassembly bytes, and `TIME_WAIT` entries with LRU eviction.
3. **Slowloris & zero-window timeouts**: Abort connections that advertise `rwnd = 0` or fail to complete HTTP headers within a strict deadline (e.g., 10s).
4. **Strict `RST` validation**: Enforce RFC 9293 challenge-ACKs ([Chapter 10](10-closing.md)) so off-path attackers cannot reset live sessions.
5. **Hash-flooding resistance**: Use SipHash / randomized seeds for your 4-tuple connection `HashMap` (see [HashMap hashers and hash flooding](../07-collections-and-strings/03b-hashmap-hashers-and-hash-flooding.md)).

## Reference materials

- [RFC 4987 — TCP SYN Flooding Attacks and Common Mitigations](https://www.rfc-editor.org/info/rfc4987/)
- [RFC 5927 — ICMP Attacks against TCP](https://www.rfc-editor.org/rfc/rfc5927)
- [HashMap hashers and hash flooding](../07-collections-and-strings/03b-hashmap-hashers-and-hash-flooding.md)
