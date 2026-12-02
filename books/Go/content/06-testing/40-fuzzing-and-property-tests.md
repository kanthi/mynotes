---
title: Fuzzing and Property-Style Tests
---

# Fuzzing and Property-Style Tests

## Overview

Unit tests verify examples you already thought of. **Coverage-guided fuzzing** (`go test -fuzz`, built directly into the Go toolchain) continuously mutates inputs to discover new code branches, edge-case panics, integer overflows, and broken round-trip invariants that humans miss.

![Go Coverage-Guided Fuzzing Loop](../../images/diagram-go-fuzzing-loop.svg)

## How Go's Native Fuzzer Works

1. **Seed Corpus:** `f.Add(...)` and any files committed under `testdata/fuzz/<FuzzName>/` run on every normal `go test ./...` invocation (even without `-fuzz`).
2. **Mutation + Coverage Feedback:** When you run `go test -fuzz=FuzzXxx -fuzztime=30s`, Go instruments branches, mutates seed inputs, and retains any input that reaches a previously unseen basic block.
3. **Automatic Minimization:** When an input triggers a panic or `t.Fatalf`, Go shrinks it down to the smallest reproducing input and writes it to `testdata/fuzz/<FuzzName>/<hash>`. Commit that file alongside your fix so the bug can never regress.

## Complete Runnable Example: Fuzzing a Framed Key-Value Codec

Save these two files in an empty directory and run:

```bash
go mod init example/kvcodec
go test -v
go test -fuzz=FuzzDecodeRoundTrip -fuzztime=10s
```

`codec.go`:

```go
package kvcodec

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
)

var ErrMalformed = errors.New("malformed record")

// Encode formats key=value with a length prefix: "<len(key)>:<key>=<val>".
func Encode(key, val string) string {
	return fmt.Sprintf("%d:%s=%s", len(key), key, val)
}

// Decode parses "<len(key)>:<key>=<val>" without ever panicking on arbitrary input.
func Decode(raw string) (key, val string, err error) {
	colon := strings.IndexByte(raw, ':')
	if colon <= 0 {
		return "", "", ErrMalformed
	}
	klen, err := strconv.Atoi(raw[:colon])
	if err != nil || klen < 0 {
		return "", "", ErrMalformed
	}
	rest := raw[colon+1:]
	// Guard against overflow or out-of-bounds slicing on malicious length prefixes
	if klen >= len(rest) || rest[klen] != '=' {
		return "", "", ErrMalformed
	}
	return rest[:klen], rest[klen+1:], nil
}
```

`codec_test.go`:

```go
package kvcodec

import "testing"

func FuzzDecodeRoundTrip(f *testing.F) {
	// Seed corpus covering normal, empty, unicode, and delimiter-heavy cases
	f.Add("host", "localhost")
	f.Add("a:b=c", "x=y:z")
	f.Add("", "")
	f.Add("key", "value\nwith\x00nulls")

	f.Fuzz(func(t *testing.T, key, val string) {
		encoded := Encode(key, val)
		gotKey, gotVal, err := Decode(encoded)
		if err != nil {
			t.Fatalf("Decode(Encode(%q, %q)) = %q failed: %v", key, val, encoded, err)
		}
		if gotKey != key || gotVal != val {
			t.Fatalf("round-trip mismatch: got (%q, %q), want (%q, %q)", gotKey, gotVal, key, val)
		}
	})
}

func FuzzDecodeNoPanic(f *testing.F) {
	f.Add("4:host=localhost")
	f.Add("99999999999999999999:abc=def")
	f.Add("-1:a=b")
	f.Add(":")
	f.Add("")

	f.Fuzz(func(t *testing.T, raw string) {
		// Property: Decode must NEVER panic on arbitrary untrusted strings.
		k, v, err := Decode(raw)
		if err == nil {
			// Re-encoding a valid decode must produce the exact same canonical string.
			if got := Encode(k, v); got != raw {
				t.Fatalf("non-canonical decode: raw=%q re-encoded=%q", raw, got)
			}
		}
	})
}
```

## High-Value Properties to Assert

| Property Pattern | Formula | Ideal Targets |
|------------------|---------|---------------|
| **Round-trip** | `Decode(Encode(x)) == x` | Parsers, codecs, compression, JSON/binary protocols |
| **Idempotence** | `Normalize(Normalize(x)) == Normalize(x)` | Path cleaners, URL canonicalizers, formatters |
| **Differential oracle** | `FastImpl(x) == ReferenceImpl(x)` | SIMD/optimized algorithms vs. simple reference |
| **Crash & panic freedom** | Never panics, never OOMs on arbitrary `[]byte` | Untrusted network/file parsers, HTTP headers |

## Good vs. Poor Fuzz Targets

| Good Fuzz Target | Poor Fuzz Target |
|------------------|------------------|
| Pure, deterministic parsers, validators, state machines | Functions hitting live databases or external networks |
| Fast per-iteration (< 1 ms) with bounded allocations | Slow `time.Sleep` or unbounded regex backtracking |
| Clear invariant checked on every output | Only calling `_, _ = fn(in)` when logic bugs matter |

## Production Rules of Thumb

- **Commit minimized crash files** in `testdata/fuzz/`—never delete them to make CI green.
- **Run short fuzz passes in CI** (`go test -fuzz=FuzzDecode -fuzztime=15s ./...`) and longer nightly runs for security-critical parsers.
- **Pair with `-race`** when fuzzing concurrent data structures (`go test -race -fuzz=FuzzRingBuffer -fuzztime=10s`).

## Try Next

1. Deliberately remove the `klen >= len(rest)` check in `Decode` and run `go test -fuzz=FuzzDecodeNoPanic -fuzztime=5s` to watch the fuzzer find a slice-bounds panic in milliseconds and write a minimized reproducer to `testdata/fuzz/`.
2. Write a differential fuzz test comparing a custom UTF-8 validator or integer parser against the standard library.
