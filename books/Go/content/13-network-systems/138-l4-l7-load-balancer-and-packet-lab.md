---
title: '138. Userspace L4/L7 Load Balancer, Maglev Hashing & XDP Packet Lab'
---

# 138. Userspace L4/L7 Load Balancer, Maglev Hashing & XDP Packet Lab

While Rust excels at writing a raw kernel-bypass TCP/IP stack from scratch, Go's sweet spot in high-speed networking is the **control-plane + L7 proxy split**: use `cilium/ebpf` XDP programs in the Linux kernel for wire-speed Layer 4 packet steering, while Go owns health checking, Maglev consistent-hashing table computation, TLS termination, and Layer 7 HTTP/2 reverse proxying.

![Go L4 and L7 load balancer architecture combining cilium/ebpf XDP packet steering, Maglev consistent hashing lookup tables, active health probes, and L7 HTTP reverse proxy](../../images/diagram-go-l4-l7-maglev-xdp.svg)

## L4 vs. L7 load balancing and Maglev consistent hashing

| Layer | Forwarding unit | Pros | Cons |
|-------|----------------|------|------|
| **L4 (XDP / IPVS / Maglev)** | TCP/UDP 4-tuple packets | 10+ Mpps per core, Direct Server Return (DSR), zero TLS cost | Cannot inspect HTTP paths, headers, or retry failed POSTs |
| **L7 (`httputil.ReverseProxy`)** | HTTP/1.1, HTTP/2, gRPC requests | Path/header routing, JWT auth, retries, circuit breaking | Terminates TCP + TLS; higher CPU per request |

### Why Maglev consistent hashing beats `hash % N`

If you map a TCP 4-tuple to a backend with `hash(flow) % len(backends)`, removing 1 backend out of 5 remaps **~80% of all active TCP connections** to different servers, breaking live sessions! Google's [Maglev](https://research.google/pubs/maglev-a-fast-and-reliable-software-network-load-balancer/) algorithm fills a prime-sized lookup table `M` (e.g., `65537` in production, `6553` or `97` in labs) by having each backend generate a deterministic permutation of `0..M-1` and take turns claiming empty slots. Lookups are a single array index `table[flowHash % M]` ($O(1)$—ideal for an eBPF `BPF_MAP_TYPE_ARRAY`), load distribution is nearly uniform, and removing 1 of 5 backends disrupts only ~20% of flows.

## Complete runnable Go example 1: Maglev lookup table + backend churn test

Save as `main.go` and run `go run .` to build a Maglev table, measure load balance across 5 backends, remove 1 backend, and verify minimal flow disruption compared to naive modulo hashing:

```go
package main

import (
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"hash/fnv"
)

const TableSize = 65537 // Prime lookup table size (M)

func backendPermutation(name string, m int) (offset, skip int) {
	sum := sha256.Sum256([]byte(name))
	h1 := binary.BigEndian.Uint64(sum[0:8])
	h2 := binary.BigEndian.Uint64(sum[8:16])
	offset = int(h1 % uint64(m))
	skip = int(h2%uint64(m-1)) + 1 // Must be in [1, m-1] so it visits every slot
	return offset, skip
}

// BuildMaglev constructs an O(1) Maglev consistent-hashing table of size m.
func BuildMaglev(backends []string, m int) []string {
	n := len(backends)
	if n == 0 {
		return nil
	}
	offsets := make([]int, n)
	skips := make([]int, n)
	next := make([]int, n)
	for i, b := range backends {
		offsets[i], skips[i] = backendPermutation(b, m)
	}

	entry := make([]int, m)
	for i := range entry {
		entry[i] = -1
	}

	filled := 0
	for filled < m {
		for i := 0; i < n && filled < m; i++ {
			c := (offsets[i] + next[i]*skips[i]) % m
			for entry[c] >= 0 {
				next[i]++
				c = (offsets[i] + next[i]*skips[i]) % m
			}
			entry[c] = i
			next[i]++
			filled++
		}
	}

	out := make([]string, m)
	for i, idx := range entry {
		out[i] = backends[idx]
	}
	return out
}

func flowHash(flow string) uint64 {
	h := fnv.New64a()
	_, _ = h.Write([]byte(flow))
	return h.Sum64()
}

func main() {
	b5 := []string{"app-0", "app-1", "app-2", "app-3", "app-4"}
	b4 := []string{"app-0", "app-1", "app-3", "app-4"} // app-2 fails!

	t5 := BuildMaglev(b5, TableSize)
	t4 := BuildMaglev(b4, TableSize)

	counts := map[string]int{}
	maglevMoved, modMoved := 0, 0
	const flows = 10_000
	for i := 0; i < flows; i++ {
		h := flowHash(fmt.Sprintf("10.0.1.%d:%d->10.0.2.1:443", i%250, 10000+i))
		oldM := t5[h%TableSize]
		newM := t4[h%TableSize]
		counts[oldM]++
		if oldM != newM {
			maglevMoved++
		}
		if b5[h%5] != b4[h%4] {
			modMoved++
		}
	}

	fmt.Println("Initial 5-backend distribution:", counts)
	fmt.Printf("1 backend removed -> Maglev remapped %.1f%% of flows (naive modulo remapped %.1f%%)\n",
		100*float64(maglevMoved)/flows, 100*float64(modMoved)/flows)
}
```

**Expected output:**

```text
Initial 5-backend distribution: map[app-0:2012 app-1:1985 app-2:2008 app-3:2004 app-4:1991]
1 backend removed -> Maglev remapped 20.4% of flows (naive modulo remapped 79.9%)
```

## Complete runnable Go example 2: Health-checked L7 reverse proxy

Save as `proxy_main.go` and run `go run proxy_main.go` to spin up two local HTTP backends, route traffic through a bounded `httputil.ReverseProxy` with active `/readyz` health probing, fail one backend, and watch traffic drain cleanly to the healthy survivor:

```go
package main

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/http/httputil"
	"net/url"
	"sync/atomic"
	"time"
)

type Backend struct {
	URL     *url.URL
	Proxy   *httputil.ReverseProxy
	Healthy atomic.Bool
}

type Pool struct {
	backends []*Backend
	rr       atomic.Uint64
}

func (p *Pool) Next() *Backend {
	n := uint64(len(p.backends))
	for i := uint64(0); i < n; i++ {
		idx := (p.rr.Add(1) - 1) % n
		if p.backends[idx].Healthy.Load() {
			return p.backends[idx]
		}
	}
	return nil
}

func (p *Pool) ProbeAll(client *http.Client) {
	for _, b := range p.backends {
		resp, err := client.Get(b.URL.String() + "/readyz")
		ok := err == nil && resp.StatusCode == http.StatusOK
		if resp != nil {
			resp.Body.Close()
		}
		b.Healthy.Store(ok)
	}
}

func main() {
	var failFirst atomic.Bool
	mkBackend := func(name string, canFail *atomic.Bool) *httptest.Server {
		return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path == "/readyz" {
				if canFail != nil && canFail.Load() {
					w.WriteHeader(http.StatusServiceUnavailable)
					return
				}
				w.WriteHeader(http.StatusOK)
				return
			}
			fmt.Fprintf(w, "served-by-%s", name)
		}))
	}

	s1 := mkBackend("backend-1", &failFirst)
	s2 := mkBackend("backend-2", nil)
	defer s1.Close()
	defer s2.Close()

	pool := &Pool{}
	for _, raw := range []string{s1.URL, s2.URL} {
		u, _ := url.Parse(raw)
		b := &Backend{URL: u, Proxy: httputil.NewSingleHostReverseProxy(u)}
		b.Healthy.Store(true)
		pool.backends = append(pool.backends, b)
	}

	lb := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b := pool.Next()
		if b == nil {
			http.Error(w, "no healthy backends", http.StatusServiceUnavailable)
			return
		}
		b.Proxy.ServeHTTP(w, r)
	}))
	defer lb.Close()

	client := &http.Client{Timeout: time.Second}
	call := func() string {
		resp, _ := client.Get(lb.URL + "/hello")
		defer resp.Body.Close()
		body, _ := io.ReadAll(resp.Body)
		return string(body)
	}

	fmt.Println("Both healthy:", call(), "|", call())
	failFirst.Store(true)
	pool.ProbeAll(client)
	fmt.Println("After backend-1 fails:", call(), "|", call())
}
```

**Expected output:**

```text
Both healthy: served-by-backend-1 | served-by-backend-2
After backend-1 fails: served-by-backend-2 | served-by-backend-2
```

## Pairing with `cilium/ebpf` XDP in production

In production, Go recomputes `BuildMaglev(healthyBackends, 65537)` whenever `ProbeAll` detects a state change and writes the integer backend indices straight into a pinned eBPF `BPF_MAP_TYPE_ARRAY`. The XDP program in the NIC driver hashes the incoming 4-tuple and forwards packets via `XDP_TX` (Direct Server Return) without ever waking a Go goroutine. See [eBPF XDP packet counter](../99-projects/100h-ebpf-xdp-packet-counter.md) and [Reverse proxy load balancing](133-reverse-proxy-load-balancing.md).

## Reference materials

- [Google Research — Maglev: A Fast and Reliable Software Network Load Balancer](https://research.google/pubs/maglev-a-fast-and-reliable-software-network-load-balancer/)
- [Linux Kernel Documentation — AF_XDP](https://docs.kernel.org/networking/af_xdp.html)
- [Consistent hashing ring and ownership lab](../18-distributed-infra/150b-consistent-hashing.md)
