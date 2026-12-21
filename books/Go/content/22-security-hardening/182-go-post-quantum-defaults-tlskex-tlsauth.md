---
title: 'Go Post-Quantum Defaults: tlskex, tlsauth, and the Checksum Database'
---

# Go Post-Quantum Defaults: tlskex, tlsauth, and the Checksum Database

After this page you will know what changed in Go's cryptography defaults in December 2026, which settings silently turn post-quantum protection off, and how to enforce stricter policy with two new `GODEBUG` knobs. It follows [Go 1.27.5 and 1.26.12: Proxy Pooling, Parser Limits, and Rebuilding](181-go-1-27-5-security-rebuild.md): the same point releases that fixed six standard-library CVEs also moved the post-quantum defaults, a fact the Go team spelled out on 17 December 2026.

## Why now

On 2 December 2026 the U.S. National Security Agency urged an immediate move to post-quantum cryptography after frontier AI companies disclosed new cryptographic discoveries. The Go team's response was not a new algorithm — Go has preferred the hybrid key exchange `X25519MLKEM768` in `crypto/tls` since Go 1.24 — but a tightening of defaults and policy controls in Go 1.26.12, Go 1.27.5, and Go 1.28, plus a recommendation to stay ready to update toolchains over the coming months. Treat this as a defaults-and-operations change, not a flag day: most programs get stronger behaviour by rebuilding, and the risks are in configuration that quietly opts out.

## The supply chain got a second signature

The Go Checksum Database (`sum.golang.org`) is the transparency log that lets `cmd/go` verify module downloads against `go.sum`. Its log now carries two signatures: the legacy Ed25519 signature and a new ML-DSA-44 signature. From Go 1.26.12, Go 1.27.5, and Go 1.28 onward, `cmd/go` verifies **both** when downloading modules.

Two operational consequences follow:

- **Upgrade the machines that fetch.** Local toolchains and CI systems that fetch `go.sum` lines for new or updated dependencies, or that fetch toolchain updates, are the ones doing this verification. An old toolchain still works, but it only checks the classical signature.
- **This is separate from `govulncheck`.** See [Supply Chain and Dependencies](176-supply-chain-dependencies.md) for vulnerability scanning; checksum-database verification answers "is this the module the log recorded?", not "is this module safe?".

## TLS confidentiality: what the client now sends

`crypto/tls` has supported and preferred `X25519MLKEM768` since Go 1.24, so connections to modern peers already resist passive recording and later decryption (harvest-now-decrypt-later). The December change is about legacy peers:

- TLS 1.3 clients now send only `X25519MLKEM768` and P-384 key shares, instead of also offering X25519 and P-256. The aim is to avoid negotiating the 256-bit groups with legacy servers that would otherwise pick them.
- All clients and TLS 1.3 servers now prefer P-384 and P-521 over X25519/P-256 by default. TLS 1.3 servers do not yet force an extra round trip to upgrade a weak key share, and TLS 1.2 servers still respect the client's preference order; both may change.
- The cost is measurable CPU on the client: the Go team measured roughly 26–33% higher client CPU per handshake to a post-quantum-capable server, 110–147% to other TLS 1.3 servers, and 129–175% to TLS 1.2 servers, and is working on improving it. Budget handshake CPU before and after the rebuild if you run a high-connection-rate client.

Two settings silently undo the protection, and both are worth grepping for:

```bash
grep -rn "CurvePreferences" --include='*.go' .
grep -E '^go 1\.(2[0-3])' go.mod
```

Setting `tls.Config.CurvePreferences` yourself, or keeping a `go.mod` version older than `go 1.24`, can unintentionally disable post-quantum key exchange. The safe default is to leave `CurvePreferences` unset — the same "don't hand-roll transport identity" rule as [TLS / mTLS Deep Dive](171-tls-mtls-deep-dive.md).

## Enforcing policy with GODEBUG

Two new `GODEBUG` settings let you go stricter than the defaults. Neither changes behaviour until set, and the Go team may change the defaults later, so setting them now is also a rehearsal.

| Setting | Effect |
|---------|--------|
| `tlskex=pq` | TLS connections require post-quantum key exchange and TLS 1.3 |
| `tlskex=no256ecc` | Only standalone X25519/P-256 key exchanges are disabled |
| `tlsauth=no256ecc` | P-256 and Ed25519 keys are rejected; RSA, P-384, P-521, and ML-DSA continue to work |
| `tlsauth=pq` | Only ML-DSA keys work, enforced for the whole verified chain (not in Go 1.26) |
| `tlsdemote256ecc=0` | Restores the previous key-share preference behaviour |

The Go team expects `tlskex=no256ecc` to be practical in many settings and recommends rolling it out now where possible. Note the interaction for CPU: combining `tlskex=no256ecc` with `tlsdemote256ecc=0` avoids proactively sending the large post-quantum key share to servers that cannot use it, at the cost of an extra round trip to non-post-quantum TLS 1.3 servers that support P-384 or P-521.

```bash
# Enforce: no standalone 256-bit key exchange, no P-256/Ed25519 auth keys
GODEBUG=tlskex=no256ecc,tlsauth=no256ecc ./service
```

Roll these out like any other transport change: staging first, watch handshake failure rates by peer, and keep a list of peers that only speak the old groups. A peer that fails under `tlskex=pq` is telling you it has no post-quantum path at all; that is a finding, not a reason to silently drop the setting.

## TLS authentication: public versus private roots

Key exchange and authentication are separate migrations. For publicly trusted certificates there is nothing to deploy yet: no public post-quantum CA is trusted, Chrome, Apple, Mozilla, and Microsoft plan to stop trusting P-256 CAs by 15 March 2027, and the Go team plans a similar change for publicly trusted chains while watching Merkle Tree Certificates as the longer-term answer.

Private roots are different, and they are where Go programs usually live. With a private CA you can already use ML-DSA certificates (since Go 1.27) or P-384, P-521, or RSA, and enforce the choice with `tlsauth` above. One caveat from December: a Go 1.27.4 workaround for broken middleboxes caused interoperability problems with some servers offering ML-DSA chains, and a fix was in progress. Test ML-DSA chains against the actual middleboxes on your path, not only in a lab.

## SSH and FIPS notes

The same tightening reached `golang.org/x/crypto/ssh`: since v0.38.0 it has preferred the post-quantum `mlkem768x25519-sha256` key exchange when built with Go 1.24 or later, and since v0.62.0 it prefers post-quantum, P-384, P-521, and large Diffie-Hellman exchanges over the 256-bit ones. To require post-quantum exchange, pin the list explicitly:

```go
config := &ssh.ClientConfig{
    // KeyExchanges with only the post-quantum method: peers without
    // it fail instead of falling back to a classical exchange.
    Config: ssh.Config{
        KeyExchanges: []string{ssh.KeyExchangeMLKEM768X25519},
    },
}
```

If you set `ssh.Config.KeyExchanges` at all, make sure the post-quantum method is in the list. For authentication, `ssh-mldsa44-ed25519` composite keys (the type OpenSSH 10.6 and later supports) are available from `x/crypto` v0.60.0 with Go 1.27 or later; distribute the new host key to clients and prefer it via `HostKeyAlgorithms` rather than expecting clients to guess.

For FIPS 140-3 builds, Go 1.26.12, Go 1.27.5, and Go 1.28 ship Go Cryptographic Module v1.26.0 (CMVP certificate #5581), the first validated version with ML-DSA. ML-DSA options, `tlsauth=pq`, and ML-DSA checksum-database signatures are unavailable with the older v1.0.0 module, and `GOFIPS140=certified` still selects v1.0.0 until Go 1.28 — so FIPS users who want the new behaviour should select `GOFIPS140=v1.26.0` explicitly.

## Checklist

1. **Rebuild** on Go 1.27.5 / 1.26.12 or later; the defaults live in the toolchain, as with the December CVEs.
2. **Upgrade fetchers**: developer machines and CI that download modules or toolchains, so both checksum-database signatures are verified.
3. **Grep for opt-outs**: `CurvePreferences`, `go.mod` below `go 1.24`, and hand-written `KeyExchanges` lists.
4. **Measure** client handshake CPU after the rebuild, especially against TLS 1.2 and non-post-quantum peers.
5. **Trial** `GODEBUG=tlskex=no256ecc` (and `tlsauth=no256ecc` for private roots) in staging; record which peers fail.
6. **Plan** private-root certificate migration to P-384/P-521 or ML-DSA, and watch the 15 March 2027 public P-256 CA deadline for anything browser-facing.

## Sources

- Go Blog, "Go, 256-bit ECC, and Post-Quantum Cryptography", 17 December 2026: <https://go.dev/blog/go-256ecc-pqc>
- Go 1.27.5 / 1.26.12 security release, 8 December 2026 (previous chapter): <https://go.dev/blog/go-256ecc-pqc> and the release history linked from it.

*Staged by king@muse, 2026-12-18.*
