---
title: '16. rginx'
---

# 16. rginx

The best stress test for a custom TCP/IP stack is running a real application protocol on top of it against standard HTTP clients and load generators. **`rginx`** is a compact, zero-allocation HTTP/1.1 static-file and reverse-proxy server running directly on our single-threaded executor ([Chapter 13](13-an-executor-and-real-applications.md)) and multi-core `AF_XDP` workers ([Chapter 15](15-many-cores.md)).

## Zero-allocation HTTP/1.1 request parsing

Because `rginx` reuses one fixed 8 KiB read buffer per connection, request parsing borrows `&[u8]` slices directly out of the buffer—allocating **zero heap strings** per request:

```rust
#[derive(Debug, Clone, Copy)]
pub struct HttpRequest<'a> {
    pub method: &'a [u8],
    pub path: &'a [u8],
    pub keep_alive: bool,
}

pub enum ParseStatus<'a> {
    Complete(HttpRequest<'a>, usize), // (request, bytes_consumed)
    Incomplete,
    BadRequest,
}

pub fn parse_http1(buf: &[u8]) -> ParseStatus<'_> {
    let Some(header_end) = buf.windows(4).position(|w| w == b"\r\n\r\n") else {
        return if buf.len() > 8192 { ParseStatus::BadRequest } else { ParseStatus::Incomplete };
    };
    let head = &buf[..header_end];
    let mut lines = head.split(|&b| b == b'\n');
    let Some(first) = lines.next() else {
        return ParseStatus::BadRequest;
    };
    let first = first.strip_suffix(b"\r").unwrap_or(first);
    let mut parts = first.split(|&b| b == b' ');
    let (Some(method), Some(path), Some(version)) = (parts.next(), parts.next(), parts.next()) else {
        return ParseStatus::BadRequest;
    };
    if version != b"HTTP/1.1" && version != b"HTTP/1.0" {
        return ParseStatus::BadRequest;
    }

    let mut keep_alive = version == b"HTTP/1.1";
    for line in lines {
        let line = line.strip_suffix(b"\r").unwrap_or(line);
        if line.len() >= 11 && line[..11].eq_ignore_ascii_case(b"connection:") {
            let val = line[11..].trim_ascii();
            if val.eq_ignore_ascii_case(b"close") {
                keep_alive = false;
            } else if val.eq_ignore_ascii_case(b"keep-alive") {
                keep_alive = true;
            }
        }
    }
    ParseStatus::Complete(HttpRequest { method, path, keep_alive }, header_end + 4)
}
```

## HTTP/1.1 keep-alive, pre-framed responses, and benchmarking

- **Keep-alive reuse**: Keeping the TCP connection open across requests eliminates the 3-way handshake and Slow Start ramp-up, letting `rginx` sustain high RPS on small payloads.
- **Static response pre-framing**: Pre-format common HTTP headers (`HTTP/1.1 200 OK\r\nContent-Length: ...\r\n\r\n`) once at startup so each request writes bytes directly into the TCP send ring without formatting overhead.
- **Comparing against the kernel**: Benchmark `rginx` on `AF_XDP` against a standard kernel HTTP server (`nginx` or `axum`) over your TAP/lab link with `wrk`, recording p50, p99, p99.9 latency, and CPU cycles per request.

## Reference materials

- [Reverse proxies and load balancers in Rust](../26-networking-and-sockets/03-reverse-proxies-and-load-balancers.md)
- [Profiling and zero-copy systems](../30-observability-and-sre/02-profiling-zero-copy-and-deployment.md)
