# TCP, UDP & Custom Wire Protocols

Network protocols sit at the boundary between untrusted byte streams and typed application logic. Blood makes this boundary clean by combining **refinement-checked header sizes**, **zero-copy `view` frame parsers**, and **structured concurrency** so every accepted TCP connection lives inside a bounded `scope`.

## Designing a Length-Prefixed Binary Frame

TCP is a byte stream, not a message stream. Always frame messages explicitly with a fixed header (magic version byte, opcode, and bounded payload length):

```blood
pub type FrameLen = u32 where self <= 1_048_576; // 1 MiB max frame

pub enum Opcode {
    Ping,
    Pong,
    Put,
    Get,
}

pub enum WireError {
    Incomplete,
    UnknownOpcode(u8),
    FrameTooLarge(u32),
}

pub struct DecodedFrame {
    pub op: Opcode,
    pub payload_start: u64,
    pub payload_end: u64,
    pub consumed: u64,
}
```

### Zero-Copy Frame Decoding with `@budget`

Decode headers directly from a `view Vec<u8>` buffer and return offsets rather than copying payloads into fresh heap buffers:

```blood
@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn decode_header(buf: view Vec<u8>) -> DecodedFrame fails { WireError } {
    if buf.len() < 5 {
        fail WireError.Incomplete;
    }
    let op_byte = buf.get(0);
    let op = match op_byte {
        1 => Opcode.Ping,
        2 => Opcode.Pong,
        3 => Opcode.Put,
        4 => Opcode.Get,
        other => fail WireError.UnknownOpcode(other),
    };
    let raw_len = std.bytes.read_u32_le(buf, 1);
    let len = FrameLen.check(raw_len)
        catch _ => fail WireError.FrameTooLarge(raw_len);

    let total = 5 + (len as u64);
    if buf.len() < total {
        fail WireError.Incomplete;
    }
    DecodedFrame {
        op,
        payload_start: 5,
        payload_end: total,
        consumed: total,
    }
}

pub fn encode_frame(op: Opcode, payload: view Vec<u8>) -> Vec<u8> fails { WireError } {
    let len = FrameLen.check(payload.len() as u32)
        catch _ => fail WireError.FrameTooLarge(payload.len() as u32);
    let out = Vec.with_capacity(5 + payload.len());
    let tag: u8 = match op {
        Opcode.Ping => 1,
        Opcode.Pong => 2,
        Opcode.Put => 3,
        Opcode.Get => 4,
    };
    out.push(tag);
    std.bytes.push_u32_le(mut out, len);
    std.bytes.extend_view(mut out, payload);
    out
}
```

## Structured Per-Connection TCP Server

When accepting TCP connections under `needs { std.sys.Net }`, spawn each connection handler inside a `scope` with `with_timeout` so slow clients cannot pin server resources indefinitely and shutdown cleanly cancels every active handler:

```blood
pub fn serve_echo(addr: view str) needs { std.sys.Net, std.sys.Stdio } {
    let listener = std.sys.Net.tcp_listen(addr) catch err => {
        std.sys.Stdio.eprintln("listen failed on {addr}: {err}");
        return;
    };
    defer std.sys.Net.close_listener(move listener);

    std.tasks.scope(|s| {
        while true {
            let conn = std.sys.Net.accept(mut listener) catch _ => break;
            s.fork(|| handle_connection(move conn));
        }
    });
}

fn handle_connection(move conn: std.sys.Net.TcpStream) needs { std.sys.Net } {
    defer std.sys.Net.close_stream(move conn);

    let buf = Vec.with_capacity(4096);
    while true {
        let read_res = std.tasks.with_timeout(5_000, || {
            std.sys.Net.read_into(mut conn, mut buf)
        });
        match read_res {
            Result.Ok(0) => break,
            Result.Ok(_) => {
                match try decode_header(buf) {
                    Result.Ok(frame) => {
                        let reply = encode_frame(Opcode.Pong, buf.slice_view(frame.payload_start, frame.payload_end))
                            catch _ => break;
                        let _ = try std.sys.Net.write_all(mut conn, reply);
                        buf.drain_prefix(frame.consumed);
                    }
                    Result.Err(WireError.Incomplete) => continue,
                    Result.Err(_) => break,
                }
            }
            Result.Err(_) => break,
        }
    }
}
```

## Property-Testing Partial & Coalesced Reads

TCP may split one frame across three reads or coalesce two frames into one buffer. Test `decode_header` against arbitrary split points using `std.Tape`:

```blood
@test
fn wire_protocol_roundtrips_under_arbitrary_chunking(seed: u64, mut random: std.Tape) {
    let msg = std.text.into_bytes("ping-payload");
    let wire = encode_frame(Opcode.Ping, msg) ?? panic("encode failed");

    let split = random.u64_range(0, wire.len());
    let partial = wire.slice_view(0, split);
    if split < wire.len() {
        let r = try decode_header(partial);
        std.assert(r.is_err());
    }

    let full = decode_header(wire) ?? panic("full decode failed");
    std.assert_eq(full.consumed, wire.len());
}
```

## Further Practice

Try [streaming UTF-8 records across reads](05-streaming-utf8-records.md) to test how a decoder handles split characters, oversized messages and end of input.
