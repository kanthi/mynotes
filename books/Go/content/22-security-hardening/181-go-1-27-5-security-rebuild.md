---
title: 'Go 1.27.5 and 1.26.12: Proxy Pooling, Parser Limits, and Rebuilding'
---

# Go 1.27.5 and 1.26.12: Proxy Pooling, Parser Limits, and Rebuilding

After this page you will know what the six security fixes in Go 1.27.5 and Go 1.26.12 (8 December 2026) actually change, which of your services each one can reach, and why the fix only exists once a binary is rebuilt with the patched toolchain. It builds on [When a CA Is Distrusted](179b-ca-distrust-rebuild-your-binaries.md), which covered the same rebuild rule for the October 2026 `crypto/x509` denylist.

## What shipped

On 8 December 2026 the Go team released Go 1.27.5 and Go 1.26.12 as minor point releases with six security fixes, all in the standard library packages that parse network input: `net/http`, `net/http/httputil`, `mime`, `mime/multipart`, and `encoding/json` (with `encoding/json/v2` on the 1.27 line). Five are resource-exhaustion bugs, where a small hostile input makes a program spend CPU or memory out of proportion to the input. One is a confidentiality bug in the HTTP client. The announcement does not say whether any of them was exploited before the fix.

| CVE | Package | Failure | Who is exposed |
|-----|---------|---------|----------------|
| CVE-2026-97053 | `net/http` client | An encrypted connection to an HTTPS proxy was pooled under the target host's address, so a later HTTPS request to that host went to the proxy in the clear | Clients configured with an `https://` proxy that send both plain HTTP and HTTPS requests to the same target host |
| CVE-2026-97044 | `net/http` | Unicode hostnames were converted to ASCII (IDNA) with no limit on DNS label size, so a long invalid hostname cost excessive CPU | Programs that process hostnames an outsider can choose |
| CVE-2026-97050 | `encoding/json`, `encoding/json/v2` | Decoding could build a large number of unused error values, costing CPU and memory disproportionate to the input | Anything decoding untrusted JSON; `encoding/json` always enables the affected legacy error semantics, `encoding/json/v2` has them off by default |
| CVE-2026-97049 | `mime/multipart` | A small field or file name in a very long `Content-Disposition` header pinned the whole header in memory while only the name counted against parsing limits | Services accepting multipart uploads |
| CVE-2026-97048 | `net/http`, `net/http/httputil`, `mime/multipart` | Many unused RFC 2231 continuation parameters in a `Content-Type` or `Content-Disposition` header caused excessive allocations | Form parsing, `ReverseProxy`, and multipart readers |
| CVE-2026-97047 | `net/http/httputil` | A backend returning a very large number of trailers made `ReverseProxy` burn CPU in trailer deduplication | Reverse proxies in front of a hostile or compromised backend |

## The one to understand: connection pooling and authority

CVE-2026-97053 is worth slowing down for, because the bug is a lesson in what a connection pool key means.

An HTTP client pools idle connections so the next request to the same authority can reuse one. The pool key has to name *who is on the other end of the connection*, not merely who the request was about. With an `https://` proxy, the client first opens a TLS connection to the proxy itself. If it then sends a plain, unencrypted HTTP request for some target host through that proxy, the connection on the wire still terminates at the proxy.

The bug placed that proxy connection in the pool under the target host's address. A later HTTPS request to the same target host then drew the pooled connection out and sent the request — the one that was supposed to be encrypted end to end to the target — directly to the proxy, which could read it.

```text
1. Client configured with https://proxy.example
2. GET http://target.example/     via proxy   -> TLS connection to proxy,
                                                  pooled as "target.example"  (bug)
3. GET https://target.example/    expects TLS to target,
                                  reuses pooled connection -> proxy reads it
```

Two conditions had to line up: an HTTPS proxy (not the more common plain HTTP proxy), and mixed plain and encrypted requests to the same target host through one client. Narrow conditions, but exactly the kind a corporate egress proxy plus a health-check or redirect over plain HTTP can produce. The fix keeps such proxy connections out of the target's pool slot; the announcement notes the client now avoids using HTTP/2 for these proxy connections.

The general rule to carry away: **a pooled connection is an authenticated channel to a specific peer**. Any code that keys, reuses, or hands off connections — your own pool, a custom `DialContext`, a `Transport` shared across tenants — must key by the peer that actually terminated the connection, including the proxy when there is one.

## The other five: limits must be checked before the work

The remaining fixes share one shape, and it is the same shape as [Input Validation and SSRF](175-input-validation-and-ssrf.md): a limit existed, but it was applied after, or beside, the expensive work instead of before it.

- **Check length before conversion.** IDNA processing now validates DNS label length before converting a Unicode hostname to ASCII, rather than converting an unbounded label and checking later (CVE-2026-97044).
- **Count what you pin, not what you keep.** Multipart parsing counted the field name against its limits while the entire long header stayed in memory; the accounting now matches the retention (CVE-2026-97049).
- **Unused input still costs.** RFC 2231 continuation parameters that the parser ultimately ignores were still allocated for, in numbers an attacker chose (CVE-2026-97048). The same applies to JSON error values that legacy semantics constructed and then threw away (CVE-2026-97050).
- **Deduplication is an algorithm, not a detail.** Trailer handling in the HTTP server deduplicated inefficiently, so a backend could turn many trailers into quadratic CPU in the proxy (CVE-2026-97047). The server now handles large trailer counts efficiently.

When you write a parser or set limits on one, ask three questions: is the size checked before the expensive step, does the accounting cover everything retained, and is any per-item work quadratic in attacker-controlled counts? These five CVEs are one "no" each.

## Rebuilding: the fix is in the toolchain, not the host

As with the October denylist, the standard library is compiled into every Go binary. Installing Go 1.27.5 on a build host, or updating a base image, changes nothing in production until each binary is rebuilt and redeployed. Services built with Go 1.27.4 or earlier on the 1.27 line, and Go 1.26.11 or earlier on the 1.26 line, still contain the vulnerable code. Older release lines receive no fix; moving to a supported line is the remedy there.

Pin the patched toolchain so every build gets it. In `go.mod`:

```text
toolchain go1.27.5
```

Or for a single build, without editing the module:

```bash
GOTOOLCHAIN=go1.27.5 go build -o bin/service .
go version bin/service
```

```text
bin/service: go1.27.5
```

`go version` on the artifact is the evidence that matters; a CI log saying the image was updated is not. The same check audits a fleet: `go version` over a directory of binaries, or the `debug/buildinfo` scanner from [When a CA Is Distrusted](179b-ca-distrust-rebuild-your-binaries.md) with its minimum-version table updated to `v1.27.5` and `v1.26.12`.

One timing trap from this release: a vulnerability scanner can only report what its database knows. In the days immediately after 8 December, `govulncheck` results could lag the announcement while the Go vulnerability database caught up, so a clean scan on an old toolchain was not proof of safety. Treat the toolchain version in the binary as the primary check for standard library fixes, and `govulncheck` — see [Supply Chain and Dependencies](176-supply-chain-dependencies.md) — as the check for everything else. Re-run it once the database has the new entries.

## Checklist

1. **Inventory** binaries and images by the Go version embedded in them, not by what the build host claims.
2. **Rebuild** everything on the 1.27 line with Go 1.27.5 or later, and everything on the 1.26 line with Go 1.26.12 or later. Prioritise HTTP clients behind HTTPS proxies, reverse proxies, and services parsing untrusted JSON or multipart uploads.
3. **Redeploy** and confirm the running artifact reports the patched version with `go version`.
4. **Update third-party Go tools** in your images (proxies, sidecars, CLIs) to builds their maintainers made with a patched toolchain; your rebuild does not cover them.
5. **Re-scan** with `govulncheck` after the vulnerability database includes the December entries, and keep the toolchain pin in `go.mod` so the floor cannot silently drop.

> [!WARNING]
> Do not work around the proxy bug by disabling TLS verification or by splitting clients at random. The pooled-connection fix is in the patched standard library; rebuild, and keep `InsecureSkipVerify` off.

## Summary

- Go 1.27.5 and Go 1.26.12 (8 December 2026) fix six standard library security issues in `net/http`, `net/http/httputil`, `mime/multipart`, and `encoding/json`.
- CVE-2026-97053 is the confidentiality bug: an HTTPS proxy connection pooled under the target's authority could receive a later HTTPS request in the clear. Pool keys must name the peer that terminated the connection.
- The other five are resource-exhaustion bugs where limits were checked after the expensive work, accounting missed retained memory, or deduplication was quadratic.
- Nothing is fixed until binaries are rebuilt with the patched toolchain and redeployed; verify with `go version` on the artifact, and do not rely on a scanner whose database may lag the announcement.

## Sources

- Go team, *[security] Go 1.27.5 and Go 1.26.12 are released* (8 December 2026), forwarded to oss-security: <https://www.openwall.com/lists/oss-security/2026/12/08/7>
- Go release history, go1.27.5: <https://go.dev/doc/devel/release#go1.27.5>
- Go issue 83349 (CVE-2026-97053): <https://go.dev/issue/83349>
- Go downloads: <https://go.dev/dl/>
