# Security Model, `std.Unsafe`, `caps` & Hardening

Memory safety alone does not make a service secure. Blood's official security policy (`SECURITY.md`) pairs compile-time capability isolation with candid pre-alpha boundaries so you know exactly what the compiler enforces—and where you must add defense-in-depth.

## How Blood Confines `std.Unsafe` and `ffi`

Unlike languages where any transitive dependency can open an `unsafe` block and forge raw pointers, Blood enforces a strict trust boundary on `std.Unsafe`:

- **Who can use `std.Unsafe`**: Only `std`, the compiler itself, and **local workspace packages** that explicitly declare `ffi`.
- **Downloaded dependencies**: External packages you pull in **cannot** use `std.Unsafe`—even if you grant `allow_ffi: true`—so third-party Blood code cannot manufacture or dereference arbitrary raw pointers.
- **Native FFI is not a sandbox**: Granting `allow_ffi: true` lets a dependency link native C/system code that runs with all of your process's OS privileges. Review every `allow_ffi: true` entry carefully.
- **Host capabilities (`caps`)**: The compiler rejects any downloaded package that requests a host service (such as `std.sys.Fs` or `std.sys.Net`) you have not explicitly granted. Inside your own workspace, `caps` in `package.blood` restricts a package's ambient capabilities, though it does not restrict services explicitly passed in by a caller.

## `std.Map` vs. `std.SecureMap` (HashDoS Defense)

A subtle production pitfall documented in Blood's security guide:

- **`std.Map`** uses a fast, **predictable** hash function. Use it only for internal, trusted keys.
- **`std.SecureMap`** uses a collision-resistant randomized hash. **Always use `std.SecureMap`** for HTTP headers, query parameters, JSON object keys, or any key controlled by untrusted users.

```blood
// Untrusted input: always use std.SecureMap to prevent HashDoS collisions
pub fn count_headers(headers: view Vec<(str, str)>) -> std.SecureMap<str, u64> {
    let counts = std.SecureMap.new<str, u64>();
    for (name, _) in headers {
        let cur = counts.get(name) ?? 0;
        counts.insert(std.text.to_owned(name), cur + 1);
    }
    counts
}
```

## Contracts (`requires` / `ensures`) vs. Formal Proofs

Do not confuse Blood's runtime contracts with static SMT verification:

- **`requires` and `ensures`** compile to **runtime assertions** (trapping on violation). They are not static mathematical proofs.
- **Refinement types (`where`)** check literals at compile time and enforce `.check` at runtime boundaries, and enable niche layout optimizations (for example, `Option<Month>` fits in **1 byte** instead of 2 bytes).
- **`pkg/verify`** performs **exhaustive finite-state model checking** across reachable states of a model—use it for protocol invariants, locks, and state machines.

## Cryptography, TLS & Secret Handling Boundaries

In pre-alpha `v0.0.25`, Blood's CI runs constant-time checks (BINSEC/Rel, Valgrind `ctgrind`, Wycheproof, and `x509-limbo` vectors), **but none of the bundled crypto or TLS packages have undergone an independent security audit**:

- **Unaudited modules**: `std.crypto`, BLAKE3 in `std.hash`, `pkg/bls`, `pkg/jwt`, `pkg/kzg`, `pkg/merkle`, `pkg/secp256k1`, `pkg/tls`, `pkg/tls/io`, and `pkg/http/tls`.
- **Production TLS pattern**: Terminate TLS in front of your Blood service using **Caddy, nginx, HAProxy, or Cloudflare**, or link an audited native library (such as AWS-LC or libsodium) via `extern service` + `ffi`.
- **Never handle real secrets in `--dev` builds**: `--dev` binaries omit constant-time protections (and `arm64` / Argon2 currently lack dynamic constant-time test coverage).
- **Explicit secret zeroization**: Do not rely on `defer` alone to wipe key material across recoverable `@export` boundaries—explicitly zeroize sensitive buffers before returning.

## Fail-Closed Parsing & Workspace Hygiene

Blood's first-party parsers adopt fail-closed resource limits by default:

- **`pkg/zip`**: Caps archives at **16,384 entries**, **256 MiB** archive size, **64 MiB** per entry, and **128 MiB** aggregate inflated size while rejecting overlapping or duplicate entries.
- **`pkg/jwt`**: Rejects empty and case-insensitive `"none"` algorithms.
- **Untrusted repositories**: Never trust a pre-populated `.blood/` directory inside a cloned repository—delete `.blood/` and let Blood rebuild cleanly. (Projects created with `blood new` exclude `.blood/` from Git.)
- **Local command telemetry (`BLOOD_CALLS`)**: Blood sends **zero** usage telemetry over the network. Setting `BLOOD_CALLS` optionally writes a local audit log to `~/.blood/calls.jsonl` (arguments, timings, test failures, agent session ID) for local debugging.
