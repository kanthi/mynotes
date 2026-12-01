---
title: '3. Ethernet and ARP'
---

# 3. Ethernet and ARP

Before a single IP packet can cross `tap0`, your stack must speak **Ethernet II** (Layer 2 framing) and **ARP** (Address Resolution Protocol) so the Linux kernel can map `10.77.0.2` to your stack's 6-byte MAC address and vice versa.

![Wire encapsulation showing 14-byte Ethernet header, 20-byte IPv4 header, 20-byte TCP header with options, and application payload inside a 1500-byte MTU frame](../../images/diagram-rust-tcpip-frame-headers.svg)

## Zero-copy Ethernet II parsing

An Ethernet II header is **14 bytes**: 6-byte destination MAC, 6-byte source MAC, and 2-byte big-endian `EtherType` (`0x0800` for IPv4, `0x0806` for ARP). Avoid casting `&[u8]` to `#[repr(C, packed)]` structs—parse directly with slice indexing and `u16::from_be_bytes` so truncated frames return `Err` with zero `unsafe`.

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EtherType {
    Ipv4,
    Arp,
    Unknown(u16),
}

pub struct EthFrame<'a> {
    pub dst: [u8; 6],
    pub src: [u8; 6],
    pub ethertype: EtherType,
    pub payload: &'a [u8],
}

impl<'a> EthFrame<'a> {
    pub const HEADER_LEN: usize = 14;

    pub fn parse(buf: &'a [u8]) -> Result<Self, &'static str> {
        if buf.len() < Self::HEADER_LEN {
            return Err("ethernet frame shorter than 14 bytes");
        }
        let dst: [u8; 6] = buf[0..6].try_into().unwrap();
        let src: [u8; 6] = buf[6..12].try_into().unwrap();
        let raw_type = u16::from_be_bytes([buf[12], buf[13]]);
        let ethertype = match raw_type {
            0x0800 => EtherType::Ipv4,
            0x0806 => EtherType::Arp,
            other => EtherType::Unknown(other),
        };
        Ok(Self { dst, src, ethertype, payload: &buf[Self::HEADER_LEN..] })
    }

    pub fn write_header(out: &mut [u8], dst: [u8; 6], src: [u8; 6], ethertype: u16) {
        out[0..6].copy_from_slice(&dst);
        out[6..12].copy_from_slice(&src);
        out[12..14].copy_from_slice(&ethertype.to_be_bytes());
    }
}
```

## ARP request/reply and the pending-packet queue

An Ethernet/IPv4 ARP packet is **28 bytes**: `htype=1` (Ethernet), `ptype=0x0800` (IPv4), `hlen=6`, `plen=4`, `oper` (`1` = Request, `2` = Reply), sender MAC/IP, and target MAC/IP.

When your stack wants to send an IPv4 packet to `10.77.0.1` whose MAC is not yet cached:
1. Store the outbound IPv4 packet in a **bounded pending queue** keyed by next-hop IP (cap to e.g. 4 packets per IP so an unreachable peer cannot exhaust memory).
2. Broadcast an ARP Request (`dst = ff:ff:ff:ff:ff:ff`).
3. When the ARP Reply arrives, insert `(ip -> (mac, expires_at))` into your ARP table (with a 60–300s TTL) and flush the queued packets onto the wire.

```rust
use std::collections::HashMap;

#[derive(Debug, Clone, Copy)]
pub struct ArpPacket {
    pub oper: u16, // 1 = Request, 2 = Reply
    pub sha: [u8; 6],
    pub spa: [u8; 4],
    pub tha: [u8; 6],
    pub tpa: [u8; 4],
}

impl ArpPacket {
    pub const LEN: usize = 28;

    pub fn parse(buf: &[u8]) -> Result<Self, &'static str> {
        if buf.len() < Self::LEN {
            return Err("arp packet truncated");
        }
        let htype = u16::from_be_bytes([buf[0], buf[1]]);
        let ptype = u16::from_be_bytes([buf[2], buf[3]]);
        if htype != 1 || ptype != 0x0800 || buf[4] != 6 || buf[5] != 4 {
            return Err("unsupported arp hardware/protocol format");
        }
        Ok(Self {
            oper: u16::from_be_bytes([buf[6], buf[7]]),
            sha: buf[8..14].try_into().unwrap(),
            spa: buf[14..18].try_into().unwrap(),
            tha: buf[18..24].try_into().unwrap(),
            tpa: buf[24..28].try_into().unwrap(),
        })
    }

    pub fn encode_reply(&self, local_mac: [u8; 6], local_ip: [u8; 4]) -> [u8; Self::LEN] {
        let mut out = [0u8; Self::LEN];
        out[0..2].copy_from_slice(&1u16.to_be_bytes());
        out[2..4].copy_from_slice(&0x0800u16.to_be_bytes());
        out[4] = 6;
        out[5] = 4;
        out[6..8].copy_from_slice(&2u16.to_be_bytes()); // Reply
        out[8..14].copy_from_slice(&local_mac);
        out[14..18].copy_from_slice(&local_ip);
        out[18..24].copy_from_slice(&self.sha);
        out[24..28].copy_from_slice(&self.spa);
        out
    }
}

pub struct ArpTable {
    entries: HashMap<[u8; 4], ([u8; 6], u64)>, // ip -> (mac, expires_ms)
}

impl ArpTable {
    pub fn insert(&mut self, ip: [u8; 4], mac: [u8; 6], now_ms: u64) {
        self.entries.insert(ip, (mac, now_ms + 120_000));
    }

    pub fn lookup(&self, ip: [u8; 4], now_ms: u64) -> Option<[u8; 6]> {
        self.entries.get(&ip).and_then(|&(mac, exp)| (now_ms < exp).then_some(mac))
    }
}
```

## Milestone check

Run `arping -I tap0 10.77.0.2` (or `ping 10.77.0.2` and inspect `ip neigh show dev tap0`). When `10.77.0.2` transitions from `INCOMPLETE` to `REACHABLE` with your Rust stack's MAC address, Layer 2 is alive.

## Reference materials

- [RFC 894 — Transmission of IP Datagrams over Ethernet](https://www.rfc-editor.org/info/rfc894/)
- [RFC Index (RFC 826 — Ethernet Address Resolution Protocol)](https://www.rfc-editor.org/rfc-index/)
