---
title: '5. UDP and a Socket API'
---

# 5. UDP and a Socket API

UDP is the smallest useful transport protocol—just an **8-byte header** (`src_port`, `dst_port`, `length`, `checksum`)—which makes it the ideal proving ground for designing your stack's **port demultiplexer** and **ergonomic Rust socket API** before tackling TCP's 11-state machine.

## UDP framing and the IPv4 pseudo-header

Both UDP and TCP protect against misrouted IP packets by computing their checksum over a virtual **12-byte IPv4 pseudo-header** prepended to the transport segment:

```text
[ src_ip (4B) | dst_ip (4B) | zero (1B) | protocol (1B) | udp_len (2B) ] + udp_header + payload
```

In IPv4, a UDP checksum of `0x0000` means "checksum omitted"; if a computed checksum equals `0x0000`, transmit `0xFFFF` instead.

```rust
pub struct UdpDatagram<'a> {
    pub src_port: u16,
    pub dst_port: u16,
    pub payload: &'a [u8],
}

pub fn transport_checksum(src_ip: [u8; 4], dst_ip: [u8; 4], proto: u8, segment: &[u8]) -> u16 {
    let mut sum: u32 = 0;
    let mut add_bytes = |b: &[u8]| {
        let mut chunks = b.chunks_exact(2);
        for p in &mut chunks {
            sum += u16::from_be_bytes([p[0], p[1]]) as u32;
        }
        if let Some(&last) = chunks.remainder().first() {
            sum += (last as u32) << 8;
        }
    };
    let len = segment.len() as u16;
    let mut pseudo = [0u8; 12];
    pseudo[0..4].copy_from_slice(&src_ip);
    pseudo[4..8].copy_from_slice(&dst_ip);
    pseudo[9] = proto;
    pseudo[10..12].copy_from_slice(&len.to_be_bytes());

    add_bytes(&pseudo);
    add_bytes(segment);
    while (sum >> 16) != 0 {
        sum = (sum & 0xffff) + (sum >> 16);
    }
    !(sum as u16)
}

impl<'a> UdpDatagram<'a> {
    pub fn parse(src_ip: [u8; 4], dst_ip: [u8; 4], buf: &'a [u8]) -> Result<Self, &'static str> {
        if buf.len() < 8 {
            return Err("udp datagram shorter than 8 bytes");
        }
        let len = u16::from_be_bytes([buf[4], buf[5]]) as usize;
        if len < 8 || len > buf.len() {
            return Err("invalid udp length");
        }
        let cksum = u16::from_be_bytes([buf[6], buf[7]]);
        if cksum != 0 && transport_checksum(src_ip, dst_ip, 17, &buf[..len]) != 0 {
            return Err("udp checksum mismatch");
        }
        Ok(Self {
            src_port: u16::from_be_bytes([buf[0], buf[1]]),
            dst_port: u16::from_be_bytes([buf[2], buf[3]]),
            payload: &buf[8..len],
        })
    }
}
```

## Designing a Rust socket handle table

In a sans-IO stack, applications do not hold raw mutable references into the stack's `HashMap` (that would violate Rust's aliasing rules). Instead, the stack owns a **socket table** indexed by an opaque generational `SocketHandle(usize)` with bounded per-socket receive rings:

```rust
use std::collections::{HashMap, VecDeque};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct SocketHandle(pub usize);

pub struct UdpSocket {
    pub local_port: u16,
    pub rx_queue: VecDeque<([u8; 4], u16, Vec<u8>)>, // (src_ip, src_port, payload)
    pub max_queue: usize,
}

pub struct UdpTable {
    by_port: HashMap<u16, SocketHandle>,
    sockets: Vec<UdpSocket>,
}

impl UdpTable {
    pub fn bind(&mut self, port: u16, max_queue: usize) -> Result<SocketHandle, &'static str> {
        if self.by_port.contains_key(&port) {
            return Err("address already in use");
        }
        let handle = SocketHandle(self.sockets.len());
        self.sockets.push(UdpSocket { local_port: port, rx_queue: VecDeque::new(), max_queue });
        self.by_port.insert(port, handle);
        Ok(handle)
    }

    /// Returns false if no socket is bound (caller should emit ICMP Port Unreachable).
    pub fn deliver(&mut self, src_ip: [u8; 4], dgram: UdpDatagram<'_>) -> bool {
        let Some(&handle) = self.by_port.get(&dgram.dst_port) else {
            return false;
        };
        let sock = &mut self.sockets[handle.0];
        if sock.rx_queue.len() < sock.max_queue {
            sock.rx_queue.push_back((src_ip, dgram.src_port, dgram.payload.to_vec()));
        }
        true
    }
}
```

Test your UDP echo server from Linux with `nc -u 10.77.0.2 9000`—every line you type travels through TAP -> Ethernet -> IPv4 -> UDP -> `UdpTable` and bounces straight back.

## Reference materials

- [RFC Index (RFC 768 — User Datagram Protocol)](https://www.rfc-editor.org/rfc-index/)
- [Borrowing rules and aliasing in Rust](../04-borrowing-and-slices/02-the-borrowing-rules-demystified.md)
