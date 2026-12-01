---
title: '4. IPv4 and ICMP'
---

# 4. IPv4 and ICMP

With ARP resolving `10.77.0.2`, Linux immediately sends an **IPv4 packet** wrapping an **ICMP Echo Request** (`ping`). Implementing IPv4 validation, RFC 1071 ones'-complement checksums, and ICMP Echo Reply gives you end-to-end Layer 3 verification before touching transport protocols.

## The Internet checksum (RFC 1071)

IPv4, ICMP, UDP, and TCP all share the same 16-bit ones'-complement sum. A clean Rust implementation sums 16-bit big-endian words into a `u32` accumulator, folds carries back into 16 bits, and inverts the bits:

```rust
pub fn internet_checksum(data: &[u8]) -> u16 {
    let mut sum: u32 = 0;
    let mut chunks = data.chunks_exact(2);
    for pair in &mut chunks {
        sum += u16::from_be_bytes([pair[0], pair[1]]) as u32;
    }
    if let Some(&last) = chunks.remainder().first() {
        sum += (last as u32) << 8;
    }
    while (sum >> 16) != 0 {
        sum = (sum & 0xffff) + (sum >> 16);
    }
    !(sum as u16)
}
```

When verifying a received header whose checksum field is already populated, `internet_checksum(header)` evaluates to `0`.

## Zero-copy IPv4 header validation

Never trust `ihl` (Internet Header Length) or `total_len` from the wire without bounds checks:
- `version == 4` and `ihl >= 5` (minimum 20 bytes).
- `header_len = (ihl as usize) * 4 <= total_len <= buf.len()` (Ethernet frames shorter than 60 bytes are zero-padded on the wire, so `buf.len()` can legitimately exceed `total_len`—always slice the payload to `total_len`!).
- Reject or flag IP fragments (`(flags_frag & 0x3fff) != 0`) explicitly in your baseline rather than silently misparsing a non-first fragment as a TCP header.

```rust
pub struct Ipv4Packet<'a> {
    pub src: [u8; 4],
    pub dst: [u8; 4],
    pub proto: u8, // 1 = ICMP, 6 = TCP, 17 = UDP
    pub ttl: u8,
    pub payload: &'a [u8],
}

impl<'a> Ipv4Packet<'a> {
    pub fn parse(buf: &'a [u8]) -> Result<Self, &'static str> {
        if buf.len() < 20 {
            return Err("ipv4 packet shorter than 20 bytes");
        }
        let version = buf[0] >> 4;
        let ihl = (buf[0] & 0x0f) as usize * 4;
        let total_len = u16::from_be_bytes([buf[2], buf[3]]) as usize;
        if version != 4 || ihl < 20 || total_len < ihl || total_len > buf.len() {
            return Err("invalid ipv4 header lengths");
        }
        if internet_checksum(&buf[..ihl]) != 0 {
            return Err("ipv4 header checksum mismatch");
        }
        let flags_frag = u16::from_be_bytes([buf[6], buf[7]]);
        if (flags_frag & 0x3fff) != 0 {
            return Err("ipv4 fragmentation not supported in baseline");
        }
        Ok(Self {
            src: buf[12..16].try_into().unwrap(),
            dst: buf[16..20].try_into().unwrap(),
            proto: buf[9],
            ttl: buf[8],
            payload: &buf[ihl..total_len],
        })
    }
}
```

## ICMP Echo Reply (`ping`) and security hygiene

An ICMP Echo Request has `type = 8`, `code = 0`, 2-byte checksum, 2-byte identifier, 2-byte sequence number, and arbitrary payload bytes. To reply:
1. Verify `internet_checksum(icmp_payload) == 0`.
2. Copy the request bytes, set `reply[0] = 0` (`Echo Reply`), zero `reply[2..4]`, recompute `internet_checksum(&reply)`, and wrap in an IPv4 packet back to `pkt.src`.
3. **Rate-limit ICMP errors** (such as `Destination Unreachable`, Type 3) per [RFC 5927](https://www.rfc-editor.org/rfc/rfc5927) so your stack cannot be abused as an amplification reflector.

Run `ping -c 5 10.77.0.2`: seeing `< 0.2 ms` replies from your own Rust binary confirms Layer 2 + Layer 3 end-to-end.

## Reference materials

- [RFC Index (RFC 791 IPv4 & RFC 792 ICMP)](https://www.rfc-editor.org/rfc-index/)
- [RFC 5927 — ICMP Attacks against TCP](https://www.rfc-editor.org/rfc/rfc5927)
- [RFC 1122 — Requirements for Internet Hosts](https://www.rfc-editor.org/rfc/rfc1122)
