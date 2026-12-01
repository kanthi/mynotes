---
title: '6. Opening a Connection'
---

# 6. Opening a Connection

TCP is a connection-oriented byte stream. Before any application data flows, both endpoints synchronize their Initial Sequence Numbers (ISNs) and negotiate transport parameters (MSS, Window Scale, SACK Permitted, Timestamps) through the **three-way handshake** ([RFC 9293](https://www.rfc-editor.org/info/rfc9293/)).

![RFC 9293 TCP state machine showing LISTEN, SYN_RCVD, SYN_SENT, ESTABLISHED, active close FIN_WAIT_1, FIN_WAIT_2, TIME_WAIT, passive close CLOSE_WAIT, LAST_ACK, and CLOSED](../../images/diagram-rust-tcpip-state-machine.svg)

## The 4-tuple and passive vs. active open

A TCP connection is uniquely identified by its **4-tuple**: `(local_ip, local_port, remote_ip, remote_port)`.
- **Passive open (`LISTEN`)**: Server binds a port. When a `SYN` arrives, it allocates a Transmission Control Block (TCB) in `SYN_RCVD`, picks its own ISN, replies with `SYN | ACK` (`ack = peer_isn + 1`), and transitions to `ESTABLISHED` when the client's final `ACK` confirms `irs + 1` and `iss + 1`.
- **Active open (`SYN_SENT`)**: Client picks an ephemeral port and ISN, sends `SYN`, waits for `SYN | ACK`, replies with `ACK`, and enters `ESTABLISHED`.
- **Simultaneous open**: If both peers send `SYN` at the same instant, both transition `SYN_SENT -> SYN_RCVD -> ESTABLISHED`.

> [!NOTE]
> Both `SYN` and `FIN` consume **1 phantom byte** of sequence space even though they carry 0 payload bytes. That is why a `SYN` with `seq = 1000` is acknowledged with `ack = 1001`.

## Zero-copy TCP header and options parser

A TCP header is at least 20 bytes (`data_offset >= 5`, measured in 32-bit words). Everything between byte 20 and `data_offset * 4` is a TLV option stream (`kind = 0` End of Options, `kind = 1` NOP, `kind = 2, len = 4` MSS, `kind = 3, len = 3` Window Scale, `kind = 4, len = 2` SACK Permitted, `kind = 8, len = 10` Timestamps). Always validate `opt_len >= 2` and `pos + opt_len <= opts.len()`—a classic C parser bug is an infinite loop on `opt_len == 0`.

```rust
#[derive(Debug, Clone, Copy, Default)]
pub struct TcpOptions {
    pub mss: Option<u16>,
    pub window_scale: Option<u8>,
    pub sack_permitted: bool,
    pub timestamp: Option<(u32, u32)>, // (TSval, TSecr)
}

pub fn parse_tcp_options(opts: &[u8]) -> Result<TcpOptions, &'static str> {
    let mut out = TcpOptions::default();
    let mut i = 0;
    while i < opts.len() {
        match opts[i] {
            0 => break,      // EOL
            1 => { i += 1; } // NOP
            kind => {
                if i + 1 >= opts.len() {
                    return Err("truncated tcp option length");
                }
                let len = opts[i + 1] as usize;
                if len < 2 || i + len > opts.len() {
                    return Err("invalid tcp option length");
                }
                let val = &opts[i + 2..i + len];
                match (kind, len) {
                    (2, 4) => out.mss = Some(u16::from_be_bytes([val[0], val[1]])),
                    (3, 3) => out.window_scale = Some(val[0].min(14)), // RFC 7323 caps shift at 14
                    (4, 2) => out.sack_permitted = true,
                    (8, 10) => {
                        let tsval = u32::from_be_bytes(val[0..4].try_into().unwrap());
                        let tsecr = u32::from_be_bytes(val[4..8].try_into().unwrap());
                        out.timestamp = Some((tsval, tsecr));
                    }
                    _ => {} // Ignore unknown options per RFC 9293
                }
                i += len;
            }
        }
    }
    Ok(out)
}
```

## Handshake state transitions in Rust

Model connection state as an explicit Rust `enum` so fields only exist in states where they are valid, and remember to retransmit `SYN` / `SYN-ACK` with exponential backoff (1s, 2s, 4s) if the handshake packet is lost on the wire.

## Reference materials

- [RFC 9293 — Transmission Control Protocol (TCP)](https://www.rfc-editor.org/info/rfc9293/)
- [RFC 7323 — TCP Extensions for High Performance](https://www.rfc-editor.org/info/rfc7323/)
- [Real-world data modeling with Rust enums](../05-structs-and-enums/05-real-world-data-modeling-with-enums.md)
