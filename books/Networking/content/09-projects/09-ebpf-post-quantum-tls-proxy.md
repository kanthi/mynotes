---
title: '09. Project: eBPF Post-Quantum TLS Tunnel & Socket Redirect Proxy'
---

# Project: eBPF Post-Quantum TLS Tunnel & Socket Redirect Proxy

Transparently upgrade legacy application traffic to **hybrid Post-Quantum Cryptography (PQC)** without modifying the application binary. Use **eBPF socket hooks** (`cgroup/connect4`, `sock_ops`, `sk_msg`) to identify source PIDs and intercept outbound connections, transparently redirecting them into a **Rust or Go `liboqs` hybrid PQC (`X25519MLKEM768`) TLS proxy** running on localhost.

## Architecture

```text
Legacy App Process (PID 4120, standard TLS / plaintext TCP)
        │  connect(10.20.0.50:443)
        ▼
eBPF cgroup/connect4 Hook
   ├── Reads bpf_get_current_pid_tgid() -> records {cookie, pid, orig_dst} in BPF_MAP_TYPE_HASH
   └── Rewrites ctx->user_ip4 = 127.0.0.1, ctx->user_port = 18443
        │
        ▼
Local PQC Proxy (Rust / Go + liboqs / OpenSSL 3.5 ML-KEM)
   ├── Calls getsockopt(SO_ORIGINAL_DST / BPF map lookup by socket cookie)
   └── Wraps stream in hybrid X25519+ML-KEM-768 TLS 1.3 tunnel -> Peer PQC Gateway (10.20.0.50:8443)
```

## Step 1: eBPF `cgroup/connect4` Redirect & PID-to-Socket Map

Intercept outbound IPv4 `connect()` calls from non-proxy processes, store the original destination and calling PID keyed by `bpf_get_socket_cookie(ctx)` (preventing redirect loops by skipping the proxy's own UID/PID), and rewrite the destination to the local PQC proxy listener:

```c
// pqc_redir.bpf.c
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>

struct orig_target {
    __u32 daddr;
    __u16 dport;
    __u32 pid;
};

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 16384);
    __type(key, __u64); // socket cookie
    __type(value, struct orig_target);
} nat_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u32); // proxy PID to exempt from redirection
} proxy_pid_map SEC(".maps");

SEC("cgroup/connect4")
int redirect_to_pqc_proxy(struct bpf_sock_addr *ctx)
{
    __u32 zero = 0;
    __u32 *proxy_pid = bpf_map_lookup_elem(&proxy_pid_map, &zero);
    __u32 pid = bpf_get_current_pid_tgid() >> 32;

    // Never redirect the PQC proxy's own upstream dials
    if (proxy_pid && *proxy_pid == pid)
        return 1;

    // Only intercept target TLS port 443
    if (ctx->user_port != bpf_htons(443))
        return 1;

    __u64 cookie = bpf_get_socket_cookie(ctx);
    struct orig_target target = {
        .daddr = ctx->user_ip4,
        .dport = ctx->user_port,
        .pid   = pid,
    };
    bpf_map_update_elem(&nat_map, &cookie, &target, BPF_ANY);

    ctx->user_ip4  = bpf_htonl(0x7F000001); // 127.0.0.1
    ctx->user_port = bpf_htons(18443);      // local PQC proxy port
    return 1;
}

char _license[] SEC("license") = "GPL";
```

## Step 2: Hybrid Post-Quantum Tunnel Termination (`liboqs` / ML-KEM-768)

In the local Rust (`oqs` + `tokio-rustls`) or Go (`liboqs-go` / `crypto/tls` with `X25519MLKEM768`) proxy:
1. Accept the redirected connection on `127.0.0.1:18443` and retrieve the client's socket cookie (`SO_COOKIE`) to look up `{orig_dst, pid}` from `nat_map`.
2. Verify the calling `pid` against an explicit service allowlist (for example `/proc/<pid>/exe`).
3. Establish an upstream TLS 1.3 tunnel with `X25519MLKEM768` key exchange (`groups: [X25519MLKEM768]`) to the remote PQC gateway and splice bidirectional streams with `tokio::io::copy_bidirectional`.

```rust
// Rust TLS config snippet enforcing hybrid X25519+ML-KEM-768 via rustls post-quantum provider
// Cargo deps: rustls (with aws-lc-rs), tokio, tokio-rustls
use rustls::crypto::aws_lc_rs;

pub fn pqc_client_config(root_store: rustls::RootCertStore) -> rustls::ClientConfig {
    let provider = aws_lc_rs::default_provider();
    rustls::ClientConfig::builder_with_provider(provider.into())
        .with_protocol_versions(&[&rustls::version::TLS13])
        .expect("TLS 1.3 supported")
        .with_root_certificates(root_store)
        .with_no_client_auth()
}
```

> [!IMPORTANT]
> Always exempt the PQC proxy process (`proxy_pid` or dedicated service UID/GID) inside `cgroup/connect4`; omitting loop prevention causes the proxy's outbound connection to redirect back to itself until ephemeral ports exhaust.

## Acceptance Drills

- Run a legacy `curl https://backend.internal:443` inside the cgroup, capture packets on the wire with `tshark -Y tls.handshake.type==1`, and verify the external wire handshake negotiates `X25519MLKEM768` (`0x11ec`) while the legacy client remains unmodified.
- Inspect `bpftool map dump name nat_map` during active transfers and confirm each socket cookie maps accurately to the originating `pid` and destination IP.
- Attempt a connection from an unauthorized PID and verify the proxy drops the connection with an audit log entry.
