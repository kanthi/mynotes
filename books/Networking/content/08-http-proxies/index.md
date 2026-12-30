---
title: Intro
---

# Intro

**HTTP, Proxies, and Traffic Delivery** — Examine application-layer delivery, reverse/forward proxies, and load balancing: HTTP/3 stream cancellation, HPACK/QPACK header compression, HTTP request smuggling, gRPC/WebSockets/SSE/WebRTC, Caddy timeout hardening, nftables QUIC routing, Maglev consistent hashing, PROXY protocol, and HTTP CONNECT/SOCKS5 forward proxies.

## How to use this part

Pair [HTTP/3 Stream Cancellation](09-http3-stream-cancellation.md) and [HPACK and QPACK](09b-hpack-qpack-header-compression.md) with [Transport Internals](../08-transport-and-applications/index.md), and read [Load Balancer Hashing](16-load-balancer-hashing-maglev.md) alongside [L4/L7 Load Balancing](../07-d-dataplanes-and-traffic-delivery/02-l4-l7-load-balancing-dsr-and-proxies.md).

## Chapters in this part

| Chapter | File |
|---------|------|
| [Layer 4 Load Balancing and Health Checks](07-l4-load-balancing-health-checks.md) | `07-l4-load-balancing-health-checks.md` |
| [QUIC Load Balancing with nftables: Routing on Connection IDs](08-quic-load-balancing-with-nftables.md) | `08-quic-load-balancing-with-nftables.md` |
| [HTTP/3 Stream Cancellation: STOP_SENDING, RESET_STREAM, and 499](09-http3-stream-cancellation.md) | `09-http3-stream-cancellation.md` |
| [Header Compression in HTTP/2 and HTTP/3: HPACK and QPACK from the Wire Up](09b-hpack-qpack-header-compression.md) | `09b-hpack-qpack-header-compression.md` |
| [HTTP Request Smuggling: CL.TE, TE.CL and Obfuscated Transfer-Encoding](09c-http-request-smuggling.md) | `09c-http-request-smuggling.md` |
| [gRPC, WebSockets, SSE, and WebRTC Media Paths](09p-grpc-websockets-sse-and-webrtc.md) | `09p-grpc-websockets-sse-and-webrtc.md` |
| [gRPC at the Edge: Why Trailers Force a gRPC-Web Translation](09q-grpc-at-the-edge-grpc-web-translation.md) | `09q-grpc-at-the-edge-grpc-web-translation.md` |
| [Caddy 2.11.6: Slowloris idle timeouts and url_pattern matchers](10-caddy-slowloris-idle-timeouts.md) | `10-caddy-slowloris-idle-timeouts.md` |
| [Load Balancer Hashing: Modulo, Rings, Rendezvous and Maglev](16-load-balancer-hashing-maglev.md) | `16-load-balancer-hashing-maglev.md` |
| [The PROXY Protocol: Keeping the Client Address Through an L4 Proxy](25-proxy-protocol.md) | `25-proxy-protocol.md` |
| [Forward Proxies: HTTP CONNECT, SOCKS5 and the Proxy Environment Variables](26-forward-proxies-connect-socks.md) | `26-forward-proxies-connect-socks.md` |
