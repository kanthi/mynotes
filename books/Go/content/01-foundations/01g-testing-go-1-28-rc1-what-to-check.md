---
title: 'Testing Go 1.28 RC1: What to Check Before February'
---

# Testing Go 1.28 RC1: What to Check Before February

Go **1.28 release candidate 1** (`go1.28rc1`) was announced on 17 December 2026. The final release is expected in **February 2027**, and the release notes are still marked as a draft, so details can change. That makes this the right moment to test, not to upgrade production blindly: run your unit tests and load tests on the candidate, file bugs early, and keep the stable toolchain as your default.

This chapter is a checklist for that trial. It builds on [What's New in Go 1.27](01e-whats-new-in-go-1-27.md) and [Upgrading to Go 1.27](01f-upgrading-a-module-to-go-1-27.md).

## Install the candidate side by side

The `go` command can fetch the candidate without replacing your stable install:

```bash
go install golang.org/dl/go1.28rc1@latest
go1.28rc1 download
go1.28rc1 version
```

Then test a module with it:

```bash
go1.28rc1 build ./...
go1.28rc1 vet ./...
go1.28rc1 test ./...
```

> [!WARNING]
> Do not raise the `go` line in `go.mod` to `1.28` just to try the candidate. Some language changes below are gated on the language version in `go.mod`. First test with your current `go` line, fix what breaks, and only then try `go 1.28` in a branch.

## Language changes to look for

### Composite literals can drop an inferable type

Previously a composite literal could omit its type only inside an enclosing array, slice, or map literal. In Go 1.28 the type may be omitted whenever assignment context determines it:

```go
type Point struct{ X, Y float64 }

var origin Point = {}     // Point{}
var ptr *Point = {1, 2}   // &Point{1, 2}
```

This is opt-in readability, not a required rewrite. Adopt it where the repeated type adds noise; keep the explicit type where it documents intent.

### `string(int)` is no longer valid

Converting an integer to a string is now allowed only when the value's underlying type is `byte` or `rune`, or it is an untyped rune constant. The old form, long flagged by `vet`, becomes a compile error for code targeting Go 1.28:

```go
string('a') // "a"
string(97)  // invalid in Go 1.28
```

If you meant a decimal string, use `strconv.Itoa`. If you meant a character, convert through `rune` explicitly. The new `stringintconv` analyzer in `go fix` can rewrite these sites.

## Builds get leaner

The headline toolchain claim is speed and size: builds are typically about **20% faster**, and object files are roughly **20% smaller** on average. The main mechanism is "early export": as soon as type checking finishes, the compiler writes export data and unblocks downstream packages instead of waiting for object code generation. Less work compiling generics and prompter build-cache trimming help too, including a best-effort check for a nearly full disk on Linux.

Treat the 20% as a typical figure, not a promise. Measure your own cold and warm builds, especially in CI and small VMs, where cache size matters most.

## Runtime and library changes worth testing

- **Process memory profile (`procmem`)**: a new profile, reachable through `runtime/pprof.Lookup` and `net/http/pprof`, that splits memory into Go and non-Go parts. Use it when RSS is much larger than the heap profile suggests.
- **`sync.Counter`**: a counter designed to avoid contention when many goroutines update it heavily. A candidate for hot metrics paths, after benchmarking against `sync/atomic`.
- **SIMD APIs**: portable `simd` plus architecture-specific packages. Compare with the existing [SIMD with archsimd](../24-performance-engineering/186b-simd-with-archsimd.md) notes before adopting.
- **`net/http`**: a rewritten `Transport` connection pool with consistent limits across HTTP/1 and HTTP/2, and hardened form parsing with size limits on servers. Re-check any code that tuned `MaxConnsPerHost` or relied on redundant HTTP/2 connections.
- **New `go vet` analyzers**: `scannererr` (unchecked `bufio.Scanner` errors) and `sqlrowserr` (unchecked `sql.Rows` errors) catch two classic silent-failure patterns.

## Security defaults tighten again

Go 1.28 continues the post-quantum transition: `cmd/go` now requires an ML-DSA-44 signature from `sum.golang.org` in addition to Ed25519 (an explicit `GOSUMDB` setting can restore Ed25519-only verification), TLS defaults around 256-bit ECC tighten further, and TLS clients gain automatic certificate revocation checks against a local cache. Test module downloads and TLS handshakes in any environment with proxies, private module mirrors, or middleboxes, since those are where stricter defaults surface first.

## Two experiments to watch, not adopt yet

- **`GOEXPERIMENT=vetfiles`**: packages can declare extra analyzers in `go.vet` files that `go test` runs automatically on the package and its importers — API guardrails shipped with the library. Planned for Go 1.29; the design may change.
- **`GOEXPERIMENT=cgobindings`**: call precompiled C libraries without a C toolchain at build time. Promising for cgo users, but the binding definitions are explicitly subject to change.

## RC testing checklist

1. Install `go1.28rc1` side by side; keep production on the stable release.
2. Build, vet, and test with your current `go` line in `go.mod`.
3. In a branch, raise the `go` line to `1.28` and fix `string(int)` and any other newly rejected code.
4. Run `go fix` and review its rewrites, including `stringintconv`.
5. Load-test HTTP services; watch connection-pool behaviour and TLS handshake cost.
6. Compare build time and cache size in CI against Go 1.27.
7. File any regression with the Go issue tracker while it is still a candidate.

## Sources

- [Go 1.28 Release Candidate 1 announcement](https://groups.google.com/g/golang-announce/c/wM86BAyfq3c/m/4KHhZ4rvDAAJ), golang-announce, 17 December 2026.
- [Go 1.28 draft release notes](https://tip.golang.org/doc/go1.28), expected February 2027.
