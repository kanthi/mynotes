---
title: '06. Client Service Config & Load Balancing'
---

# Client Service Config & Load Balancing

Because gRPC multiplexes all RPCs over a single persistent HTTP/2 TCP connection, naive Layer-4 load balancers pin all traffic from a client to one backend pod. **Client-side load balancing** and **gRPC Service Config** solve both traffic distribution and automatic retries.

## Module Syllabus (5 Lessons)

1. Client Service Config & Timeouts
2. Automatic Client Retries
3. Introduction to Client-Side Load Balancing
4. Round Robin Load Balancing
5. Creating a Custom Load Balancing Policy

## Why L4 Load Balancers Pin gRPC Traffic

```text
With ClusterIP (L4):
  Client ──(1 persistent HTTP/2 conn)──► Pod A (100% of RPCs)   Pod B (0%)

With Headless DNS + round_robin (L7 client-side):
  Client ──(conn 1)──► Pod A (50% of RPCs)
         └─(conn 2)──► Pod B (50% of RPCs)
```

Use a Kubernetes **headless Service** (`clusterIP: None`) with a `dns:///` target so gRPC resolves all pod A-records, combined with `keepalive.ClientParameters` so dead idle sockets or stale DNS sets recycle cleanly.

## Declarative Service Config (Round-Robin + Retries + Throttling)

Pass a JSON service config via `grpc.WithDefaultServiceConfig(...)` when creating the client. Restrict retries to **idempotent** RPCs and transient codes (`UNAVAILABLE`), and configure `retryThrottling` so a degraded backend does not suffer retry amplification:

```go
package client

import (
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/keepalive"
)

const serviceConfigJSON = `{
	"loadBalancingConfig": [{"round_robin": {}}],
	"retryThrottling": {
		"maxTokens": 10,
		"tokenRatio": 0.1
	},
	"methodConfig": [{
		"name": [{"service": "todo.v1.TodoService", "method": "GetTodo"}],
		"timeout": "2s",
		"retryPolicy": {
			"maxAttempts": 4,
			"initialBackoff": "0.1s",
			"maxBackoff": "1s",
			"backoffMultiplier": 2.0,
			"retryableStatusCodes": ["UNAVAILABLE"]
		}
	}]
}`

func DialBalanced(target string, creds credentials.TransportCredentials) (*grpc.ClientConn, error) {
	// Use dns:///my-headless-svc.prod.svc.cluster.local:50051 so gRPC resolves all backend pod IPs.
	return grpc.NewClient(
		target,
		grpc.WithTransportCredentials(creds),
		grpc.WithDefaultServiceConfig(serviceConfigJSON),
		grpc.WithKeepaliveParams(keepalive.ClientParameters{
			Time:                30 * time.Second,
			Timeout:             10 * time.Second,
			PermitWithoutStream: true,
		}),
	)
}
```

> [!CAUTION]
> Never attach a blind `retryPolicy` to non-idempotent mutations (`CreatePayment`, `DecrementInventory`) unless the server enforces idempotency keys. An `UNAVAILABLE` or `DEADLINE_EXCEEDED` error can occur *after* the server processed the write.

## Custom Load Balancing Policies (Round-Robin & Least-In-Flight)

When `round_robin` is not enough (for example, heterogeneous pod sizes or slow noisy-neighbor pods), implement `base.PickerBuilder` and `balancer.Picker`. Using `PickResult.Done` lets you track in-flight RPCs per `SubConn` lock-free with `atomic.Int64`:

```go
package customlb

import (
	"math"
	"sync/atomic"

	"google.golang.org/grpc/balancer"
	"google.golang.org/grpc/balancer/base"
)

const PolicyName = "least_in_flight"

func init() {
	balancer.Register(base.NewBalancerBuilder(PolicyName, &pickerBuilder{}, base.Config{HealthCheck: true}))
}

type subConnLoad struct {
	sc       balancer.SubConn
	inFlight atomic.Int64
}

type pickerBuilder struct{}

func (*pickerBuilder) Build(info base.PickerBuildInfo) balancer.Picker {
	if len(info.ReadySCs) == 0 {
		return base.NewErrPicker(balancer.ErrNoSubConnAvailable)
	}
	nodes := make([]*subConnLoad, 0, len(info.ReadySCs))
	for sc := range info.ReadySCs {
		nodes = append(nodes, &subConnLoad{sc: sc})
	}
	return &leastInFlightPicker{nodes: nodes}
}

type leastInFlightPicker struct {
	nodes []*subConnLoad
	next  atomic.Uint64
}

func (p *leastInFlightPicker) Pick(balancer.PickInfo) (balancer.PickResult, error) {
	start := p.next.Add(1) - 1
	bestIdx := int(start % uint64(len(p.nodes)))
	bestLoad := int64(math.MaxInt64)

	for i := range len(p.nodes) {
		idx := (int(start) + i) % len(p.nodes)
		if load := p.nodes[idx].inFlight.Load(); load < bestLoad {
			bestLoad = load
			bestIdx = idx
			if load == 0 {
				break
			}
		}
	}

	chosen := p.nodes[bestIdx]
	chosen.inFlight.Add(1)
	return balancer.PickResult{
		SubConn: chosen.sc,
		Done: func(balancer.DoneInfo) {
			chosen.inFlight.Add(-1)
		},
	}, nil
}
```

## Testing and Benchmarking the Custom Picker

```go
package customlb

import (
	"errors"
	"testing"

	"google.golang.org/grpc/balancer"
	"google.golang.org/grpc/balancer/base"
)

type fakeSubConn struct{ balancer.SubConn }

func TestLeastInFlightPicker(t *testing.T) {
	b := &pickerBuilder{}

	emptyPicker := b.Build(base.PickerBuildInfo{})
	if _, err := emptyPicker.Pick(balancer.PickInfo{}); !errors.Is(err, balancer.ErrNoSubConnAvailable) {
		t.Fatalf("expected ErrNoSubConnAvailable, got %v", err)
	}

	sc1, sc2 := &fakeSubConn{}, &fakeSubConn{}
	picker := b.Build(base.PickerBuildInfo{
		ReadySCs: map[balancer.SubConn]base.SubConnInfo{
			sc1: {},
			sc2: {},
		},
	})

	// Hold one in-flight RPC on the first picked SubConn and verify the next pick goes elsewhere.
	first, err := picker.Pick(balancer.PickInfo{})
	if err != nil {
		t.Fatalf("first pick: %v", err)
	}
	second, err := picker.Pick(balancer.PickInfo{})
	if err != nil {
		t.Fatalf("second pick: %v", err)
	}
	if first.SubConn == second.SubConn {
		t.Fatal("expected second pick to route to idle SubConn")
	}
	first.Done(balancer.DoneInfo{})
	second.Done(balancer.DoneInfo{})
}

func BenchmarkLeastInFlightPick(b *testing.B) {
	picker := (&pickerBuilder{}).Build(base.PickerBuildInfo{
		ReadySCs: map[balancer.SubConn]base.SubConnInfo{
			&fakeSubConn{}: {},
			&fakeSubConn{}: {},
			&fakeSubConn{}: {},
		},
	})
	b.ReportAllocs()
	for b.Loop() {
		res, err := picker.Pick(balancer.PickInfo{})
		if err != nil {
			b.Fatal(err)
		}
		res.Done(balancer.DoneInfo{})
	}
}
```

## Checklist

- [ ] Clients targeting multi-pod services use `dns:///` + headless Service or an L7 proxy (Envoy/NGINX).
- [ ] Service config sets per-method `timeout` and `retryThrottling`.
- [ ] Only idempotent RPCs configure `retryPolicy` (`UNAVAILABLE`).
- [ ] Custom `balancer.Picker` handles `len(info.ReadySCs) == 0` via `base.NewErrPicker(balancer.ErrNoSubConnAvailable)`.

## Related Chapters

- Previous: [05. Interceptors, Metadata & Authorization](05-interceptors-metadata-authz.md)
- Next: [07. Testing gRPC Services](07-testing-grpc-services.md)
- Book foundations: [Retry and Circuit Breaker Patterns](../18-distributed-infra/152-retry-circuit-breaker-patterns.md)
