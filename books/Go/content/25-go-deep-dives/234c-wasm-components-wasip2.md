---
title: 'WebAssembly Component Model, WIT Interfaces, and wasip2'
---

# WebAssembly Component Model, WIT Interfaces, and `wasip2`

## Overview

`wasip1` gave Go a POSIX-like command model (`stdin`, `stdout`, files, `main()`), which is great for running a CLI inside a sandbox, but awkward for plugins and polyglot composition because core Wasm functions only pass raw numbers (`i32`, `i64`, `f32`, `f64`). Passing strings, structs, errors, or HTTP handlers between a Go plugin and a Rust or TypeScript host meant hand-rolling pointer/length linear-memory glue.

The **WebAssembly Component Model** and **WASI 0.2 (`wasip2`)** solve this with **WIT (WebAssembly Interface Types)** and the **Canonical ABI**—allowing Go components to export and import strongly typed interfaces without sharing linear memory.

![WebAssembly Component Model pipeline from WIT contract to Go go:wasmexport and wasip2 component](../../images/diagram-go-wasm-wasip2-components.svg)

## Core `wasip1` vs. Component Model (`wasip2`)

| Dimension | Core Module (`wasip1`) | Component (`wasip2` / WASI 0.2) |
|-----------|------------------------|----------------------------------|
| Interface types | Integers & floats over raw linear memory | Typed records, variants, lists, strings, `result<T, E>` via WIT |
| Memory boundary | Ad-hoc pointer/length host reads | Encapsulated per-component memory + `cabi_realloc` |
| Execution model | Command (`_start` runs `main()` and exits) | Reactor / Component (long-lived exports called repeatedly) |
| Composition | Single monolithic `.wasm` | Compose multiple components (for example HTTP middleware + auth filter) |
| Go toolchain path | Standard `GOOS=wasip1 GOARCH=wasm` | Standard Go `//go:wasmexport` + adapter, or TinyGo `-target=wasip2` + `wit-bindgen-go` |

## Defining a Contract with WIT

WIT separates **interfaces** (types + functions) from **worlds** (what a component imports from the host and exports to callers):

```wit
// wit/policy.wit
package acme:policy@0.1.0;

interface evaluator {
    record eval-request {
        actor: string,
        resource: string,
        action: string,
    }

    variant decision {
        allow,
        deny(string),
    }

    evaluate: func(req: eval-request) -> decision;
}

world policy-plugin {
    import wasi:clocks/wall-clock@0.2.0;
    export evaluator;
}
```

Every component built against `policy-plugin` exposes the exact same ABI regardless of whether it was written in Go, Rust, or Python.

## Exporting Go Functions with `//go:wasmexport` (Go 1.24+)

Go 1.24 added the `//go:wasmexport` compiler directive and `-buildmode=c-shared` support for `GOOS=wasip1 GOARCH=wasm`. Unlike a traditional `main()` command that tears down the Go runtime on return, a reactor module keeps the Go scheduler and garbage collector alive across repeated host calls.

```go
//go:build wasip1

package main

import (
	"unsafe"
)

// Minimal host-allocated output buffer convention for core-module exports
// before wrapping with a Preview 1 -> Preview 2 component adapter.
var lastResult []byte

//go:wasmexport evaluate_policy
func evaluatePolicy(ptr uint32, length uint32) uint64 {
	input := unsafe.Slice((*byte)(unsafe.Pointer(uintptr(ptr))), length)
	if len(input) == 0 {
		return packResult(false, "empty policy input")
	}
	if string(input) == "admin:deploy" {
		return packResult(true, "allowed")
	}
	return packResult(false, "missing admin role")
}

//go:wasmexport alloc_buf
func allocBuf(size uint32) uint32 {
	buf := make([]byte, size)
	// Keep alive in a slice or runtime.Pinner until the host finishes copying.
	lastResult = buf
	return uint32(uintptr(unsafe.Pointer(&buf[0])))
}

func packResult(allow bool, msg string) uint64 {
	lastResult = []byte(msg)
	var flag uint64
	if allow {
		flag = 1
	}
	ptr := uint64(uintptr(unsafe.Pointer(&lastResult[0])))
	ln := uint64(len(lastResult))
	return (flag << 63) | (ptr << 32) | ln
}

func main() {}
```

> [!WARNING]
> Standard Go `gc` moves stack memory and runs a concurrent garbage collector. **Never** pass a raw pointer into linear memory and let the Go object go out of scope while the host is reading it; hold a reference (or pin via `runtime.Pinner`) or copy into a Canonical ABI `cabi_realloc` buffer managed by generated bindings.

Build the reactor module with standard Go and adapt it to a `wasip2` component using Bytecode Alliance's `wasm-tools` + Preview 1 reactor adapter:

```bash
GOOS=wasip1 GOARCH=wasm go build -buildmode=c-shared -o policy.core.wasm .
wasm-tools component new policy.core.wasm \
  --adapt wasi_snapshot_preview1=wasi_snapshot_preview1.reactor.wasm \
  -o policy.component.wasm
```

## Typed `wasip2` Components with `wit-bindgen-go` and TinyGo

When you want zero manual pointer packing and native `wasip2` emission directly from the compiler, pair **`wit-bindgen-go`** (`go.bytecodealliance.org/cmd/wit-bindgen-go`) with **TinyGo** (`-target=wasip2`). `wit-bindgen-go` reads `wit/` and generates Go structs, `cm.Result` variants, and Canonical ABI lifting/lowering stubs (`//go:wasmexport` under the hood):

```bash
# Generate Go bindings from WIT into internal/gen
go tool wit-bindgen-go generate --world policy-plugin --out internal/gen ./wit

# Compile directly to a WASI 0.2 component
tinygo build -target=wasip2 -o policy.wasm ./cmd/plugin
```

Your Go code implements the generated typed `Exports` function without touching `unsafe.Pointer`:

```go
package main

import (
	"example.com/plugin/internal/gen/acme/policy/evaluator"
)

func init() {
	evaluator.Exports.Evaluate = func(req evaluator.EvalRequest) evaluator.Decision {
		if req.Actor == "alice" && req.Action == "read" {
			return evaluator.DecisionAllow()
		}
		return evaluator.DecisionDeny("access denied for actor " + req.Actor)
	}
}

func main() {}
```

> [!NOTE]
> Standard upstream Go (`gc`) tracks full native `GOOS=wasip2` target support across releases, while `GOOS=wasip1` + `//go:wasmexport` + `c-shared` already lets standard Go act as a long-lived Wasm reactor today. Always check `go tool dist list | grep wasm` for your installed toolchain.

## Testing Pure Policy Logic & ABI Framing

Keep domain logic in pure, platform-neutral Go packages (no `//go:build wasip1` tag) so `go test ./...` runs in milliseconds on your host OS, while Wasm-specific glue stays thin:

```go
package policy

import "testing"

type Request struct {
	Actor    string
	Resource string
	Action   string
}

type Decision struct {
	Allow  bool
	Reason string
}

func Evaluate(req Request) Decision {
	if req.Actor == "" || req.Resource == "" {
		return Decision{Allow: false, Reason: "actor and resource are required"}
	}
	if req.Actor == "alice" && req.Action == "read" {
		return Decision{Allow: true, Reason: "matched reader policy"}
	}
	return Decision{Allow: false, Reason: "default deny"}
}

func TestEvaluate(t *testing.T) {
	tests := []struct {
		name string
		req  Request
		want bool
	}{
		{name: "valid reader", req: Request{Actor: "alice", Resource: "doc/1", Action: "read"}, want: true},
		{name: "write denied", req: Request{Actor: "alice", Resource: "doc/1", Action: "write"}, want: false},
		{name: "empty actor", req: Request{Resource: "doc/1", Action: "read"}, want: false},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := Evaluate(tc.req)
			if got.Allow != tc.want {
				t.Fatalf("got Allow=%v (%s), want %v", got.Allow, got.Reason, tc.want)
			}
		})
	}
}
```

## Checklist

- [ ] Define cross-language plugin boundaries in `.wit` files rather than ad-hoc JSON strings when host/guest performance or strict typing matters.
- [ ] Use `-buildmode=c-shared` + `//go:wasmexport` (Go 1.24+) for reusable standard-Go reactor exports instead of re-instantiating `_start` per call.
- [ ] Protect exported buffers from GC relocation/collection across host calls; prefer generated `wit-bindgen-go` Canonical ABI stubs.
- [ ] Keep business logic in pure Go packages tested with normal `go test`, and reserve thin `//go:build wasip1` adapters for ABI wiring.

## Related Chapters

- [234. WebAssembly and wasip1](234-wasm-wasip1.md)
- [234b. Where Go's WebAssembly bytes go: measuring and shrinking a wasip1 binary](234b-wasm-binary-size.md)
- [329. CLI Plugin Architectures: `go-plugin` and `wazero`](../09-cli-tools-in-go/329-cli-plugin-architectures-go-plugin-wazero.md)
