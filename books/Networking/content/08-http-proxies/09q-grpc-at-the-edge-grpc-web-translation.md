# gRPC at the Edge: Why Trailers Force a gRPC-Web Translation

gRPC looks like plain HTTP/2 until you try to terminate it somewhere that only speaks the Fetch API. The blocker is not the protobuf framing — it is where the final status lives. A native gRPC call ends with `grpc-status` and `grpc-message` in HTTP/2 **trailers**, after the last message. Fetch-style runtimes generally do not expose response trailers to application code, so a handler written against `fetch()` cannot see or produce a native gRPC status at all.

Cloudflare's December 2026 Workers gRPC support is a clean illustration of the workaround, and of its limits. The edge translates between native gRPC on the wire and gRPC-Web inside the Worker, because gRPC-Web carries the trailer fields in a final body frame instead of HTTP/2 trailers. The client keeps speaking native gRPC over HTTP/2; the Worker only ever sees a Fetch request. This chapter explains that translation, which streaming modes survive it, and the operational traps it creates. It builds on [gRPC, WebSockets, SSE, and WebRTC Media Paths](09p-grpc-websockets-sse-and-webrtc.md).

## The translation, step by step

```text
Native gRPC client                Edge                     Worker fetch()
  HTTP/2, trailers   ──convert──▶  gRPC-Web request  ──▶   handler
  HTTP/2, trailers   ◀─convert──   gRPC-Web response ◀──   streaming Response
```

- **Inbound (Worker as server):** the edge converts the native request to gRPC-Web before invoking `fetch()`, and converts the Worker's gRPC-Web response — including its trailer frame — back into native gRPC status and trailers. No compatibility flag is needed for this direction, but gRPC must be enabled on the zone and the call must arrive over TLS on port 443; otherwise the edge answers `403 Forbidden` before the Worker runs.
- **Outbound (Worker as client):** the Worker sends a gRPC-Web request with `fetch()` and opts into conversion per request (Cloudflare exposes this as `cf.grpcWeb: "convert"`, with an `auto_grpc_convert` compatibility flag to change the default). The edge speaks native gRPC to the upstream server and hands the Worker a gRPC-Web response. If the upstream is itself proxied by Cloudflare, its zone also needs gRPC enabled.
- **Message format is untouched.** Conversion changes the protocol envelope, not the protobuf payloads; your client library still encodes and decodes messages. That is also why content-type details leak through: the edge rewrites `application/grpc-web+proto` to `application/grpc+proto`, and an upstream that only accepts bare `application/grpc` can return 404 for a valid method until you adjust the header you send.

The practical consequence is that you can implement a service method-by-method at the edge — authenticate, route, or migrate one RPC at a time — without a container, a TCP listener, or a Spectrum-style ingress proxy, while mobile and backend clients keep their existing native gRPC stubs.

## Which streaming modes survive

All four gRPC method types are supported, but "supported" depends on which side of the translation you are on, because full-duplex streaming needs a transport that can stream request bodies:

| Path | Unary | Server streaming | Client streaming | Bidirectional |
| --- | --- | --- | --- | --- |
| Native gRPC client → Worker | Yes | Yes | Yes | Full duplex |
| Worker → native gRPC server (converted) | Yes | Yes | Yes | Full duplex |
| Direct gRPC-Web / Connect → Worker | Yes | Yes | Yes | Half duplex only |
| Browser gRPC-Web transport | Yes | Yes | No | No |

Full duplex means the client can receive a reply before it finishes sending — the property that makes interactive patterns work, such as a log subscription where the client narrows the filter mid-stream without opening a new call. Half duplex forces the client to finish sending first. Note the trap: putting a direct gRPC-Web call over HTTP/2 does **not** make it full duplex; the limitation is the request-body streaming of the transport, not the HTTP version. Browser gRPC-Web transports cannot stream requests at all, so client-streaming and bidirectional methods are unavailable there regardless of the server.

## Traps that only appear after translation

> [!WARNING]
> Return the handler's streaming `Response` directly, even for unary calls. Buffering the body and returning a fixed `Content-Length` can leave the gRPC-Web trailer frame inside the body, and the native client then fails with an envelope error (Cloudflare documents `invalid envelope flags 128`) instead of receiving a status.

- **Compression:** disable message compression on native clients calling the Worker, and leave gRPC-Web trailer frames uncompressed, so the edge can turn them back into HTTP/2 trailers and preserve the final status.
- **Local development is not the real path:** the local dev server runs your `fetch()` handler but performs no native conversion, so locally you test with gRPC-Web; native gRPC behaviour (zone toggle, TLS, trailer conversion) only exists once deployed. A green local test proves the handler, not the wire path.
- **Authentication does not come for free:** edge access products that guard HTTP traffic may not cover proxied gRPC. Treat the Worker as the enforcement point — authenticate inside the handler before dispatching methods, especially for streaming calls that stay open.
- **Limits are yours to set:** per-message size and per-call deadline limits in examples are illustrative. A long-lived bidirectional stream at the edge needs explicit timeout, message-size, and backpressure decisions, or one slow consumer pins the call.

## When this pattern fits

Edge gRPC with translation suits incremental migration (move one method at a time), edge authentication and routing in front of an existing gRPC backend, browser-to-gRPC bridging where the Worker calls the service and returns JSON, and interactive streaming APIs where commands flow back to devices as telemetry arrives. It is a poor fit when you need an existing server binary unchanged (that still wants a container or VM behind a TCP ingress), when clients depend on compression or custom trailer metadata surviving untouched, or when your compliance story requires the status path to be end-to-end native rather than translated at a provider edge.

## Sources

- Cloudflare, "Build and run gRPC APIs directly on Cloudflare Workers", changelog, 23 December 2026: <https://developers.cloudflare.com/changelog/post/2026-12-23-grpc-on-workers/>
- Cloudflare Workers docs, "gRPC" (updated 23 December 2026): <https://developers.cloudflare.com/workers/runtime-apis/grpc/>
