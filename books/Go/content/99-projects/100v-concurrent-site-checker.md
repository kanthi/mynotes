---
title: '100v Project: Concurrent Site Checker'
---

# 100v Build a Concurrent Site Checker (Worker Pool & Timeouts)

This Stage 04 concurrency milestone checks dozens or thousands of URLs concurrently without spawning unbounded goroutines, reports status codes, latency, and errors, and cancels slow upstreams cleanly via `context.Context`.

## Problem Statement

Build a CLI tool `sitecheck` that:

- Accepts URLs from command-line arguments or a newline-delimited file (`-f`).
- Checks them concurrently using a **bounded worker pool** (`-workers`, default 8).
- Enforces a per-URL timeout (`-timeout`, default 3s) so a hung host never stalls the run.
- Reports HTTP status code, elapsed latency, and error reason for every URL.
- Exits cleanly on `Ctrl+C` (`signal.NotifyContext`) and passes `go test -race ./...` with zero goroutine leaks.

```text
URLs (slice / file) -> jobs chan -> [W1, W2, ..., Wk workers] -> results chan -> sorted summary
                                        |
                                        +--> context.WithTimeout per HTTP GET
```

## Module Layout

```text
sitecheck/
├── go.mod
├── checker.go        Bounded worker pool, HTTP probe, Result type
├── main.go           Flags, signal context, tabular output
└── checker_test.go   httptest.NewServer tests (fast, slow timeout, 500, -race)
```

```bash
mkdir sitecheck && cd sitecheck
go mod init example.com/sitecheck
```

## Step 1: Bounded Worker Pool (`checker.go`)

Every worker reads from `jobs` until closed or cancelled, drains the HTTP response body (so keep-alive connections can be reused), and writes one `Result` to `results`.

```go
package main

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"sync"
	"time"
)

type Result struct {
	Index   int
	URL     string
	Status  int
	Latency time.Duration
	Err     error
}

type job struct {
	index int
	url   string
}

type Checker struct {
	Client  *http.Client
	Workers int
	Timeout time.Duration
}

func NewChecker(workers int, timeout time.Duration) *Checker {
	if workers <= 0 {
		workers = 1
	}
	if timeout <= 0 {
		timeout = 3 * time.Second
	}
	transport := &http.Transport{
		MaxIdleConns:        workers * 2,
		MaxIdleConnsPerHost: workers,
		IdleConnTimeout:     30 * time.Second,
	}
	return &Checker{
		Client:  &http.Client{Transport: transport},
		Workers: workers,
		Timeout: timeout,
	}
}

// CheckAll probes every URL using at most c.Workers goroutines and returns results
// in the same order as the input slice.
func (c *Checker) CheckAll(ctx context.Context, urls []string) []Result {
	results := make([]Result, len(urls))
	if len(urls) == 0 {
		return results
	}

	workerCount := min(c.Workers, len(urls))
	jobs := make(chan job)
	var wg sync.WaitGroup

	for range workerCount {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := range jobs {
				results[j.index] = c.checkOne(ctx, j)
			}
		}()
	}

	// Producer exits promptly if parent ctx is cancelled.
FeedLoop:
	for i, u := range urls {
		select {
		case <-ctx.Done():
			results[i] = Result{Index: i, URL: u, Err: ctx.Err()}
			for k := i + 1; k < len(urls); k++ {
				results[k] = Result{Index: k, URL: urls[k], Err: ctx.Err()}
			}
			break FeedLoop
		case jobs <- job{index: i, url: u}:
		}
	}
	close(jobs)
	wg.Wait()
	return results
}

func (c *Checker) checkOne(parent context.Context, j job) Result {
	reqCtx, cancel := context.WithTimeout(parent, c.Timeout)
	defer cancel()

	start := time.Now()
	req, err := http.NewRequestWithContext(reqCtx, http.MethodGet, j.url, nil)
	if err != nil {
		return Result{Index: j.index, URL: j.url, Latency: time.Since(start), Err: fmt.Errorf("build request: %w", err)}
	}
	req.Header.Set("User-Agent", "sitecheck/1.0")

	resp, err := c.Client.Do(req)
	elapsed := time.Since(start)
	if err != nil {
		return Result{Index: j.index, URL: j.url, Latency: elapsed, Err: err}
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 1<<20))

	return Result{
		Index:   j.index,
		URL:     j.url,
		Status:  resp.StatusCode,
		Latency: elapsed,
	}
}
```

> [!NOTE]
> Writing `results[j.index] = ...` directly into a pre-allocated slice is completely race-free without a mutex because every worker writes to a **disjoint index** and `wg.Wait()` establishes the happens-before barrier before the caller reads `results`.

## Step 2: CLI Driver (`main.go`)

```go
package main

import (
	"bufio"
	"context"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

func main() {
	workers := flag.Int("workers", 8, "maximum concurrent checks")
	timeout := flag.Duration("timeout", 3*time.Second, "per-request timeout")
	listFile := flag.String("f", "", "optional file containing one URL per line")
	flag.Parse()

	urls := append([]string(nil), flag.Args()...)
	if *listFile != "" {
		fromFile, err := readURLFile(*listFile)
		if err != nil {
			fmt.Fprintln(os.Stderr, "error:", err)
			os.Exit(1)
		}
		urls = append(urls, fromFile...)
	}
	if len(urls) == 0 {
		fmt.Fprintln(os.Stderr, "usage: sitecheck [-workers 8] [-timeout 3s] [-f urls.txt] [url...]")
		os.Exit(2)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	checker := NewChecker(*workers, *timeout)
	results := checker.CheckAll(ctx, urls)

	failed := 0
	for _, r := range results {
		if r.Err != nil {
			failed++
			fmt.Printf("ERR  %-8s %s (%v)\n", r.Latency.Round(time.Millisecond), r.URL, r.Err)
			continue
		}
		if r.Status >= 400 {
			failed++
		}
		fmt.Printf("%3d  %-8s %s\n", r.Status, r.Latency.Round(time.Millisecond), r.URL)
	}
	if failed > 0 {
		os.Exit(1)
	}
}

func readURLFile(path string) ([]string, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()

	var out []string
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		out = append(out, line)
	}
	return out, sc.Err()
}
```

## Step 3: Race-Clean Tests with `httptest` (`checker_test.go`)

```go
package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestCheckAllWorkerPoolAndTimeout(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/ok":
			w.WriteHeader(http.StatusOK)
		case "/fail":
			w.WriteHeader(http.StatusInternalServerError)
		case "/slow":
			select {
			case <-time.After(400 * time.Millisecond):
				w.WriteHeader(http.StatusOK)
			case <-r.Context().Done():
			}
		}
	}))
	defer srv.Close()

	urls := []string{
		srv.URL + "/ok",
		srv.URL + "/fail",
		srv.URL + "/slow",
		srv.URL + "/ok",
	}

	checker := NewChecker(2, 80*time.Millisecond)
	results := checker.CheckAll(context.Background(), urls)

	if len(results) != len(urls) {
		t.Fatalf("got %d results, want %d", len(results), len(urls))
	}
	if results[0].Err != nil || results[0].Status != http.StatusOK {
		t.Fatalf("results[0] = %+v, want 200 OK", results[0])
	}
	if results[1].Err != nil || results[1].Status != http.StatusInternalServerError {
		t.Fatalf("results[1] = %+v, want 500", results[1])
	}
	if !errors.Is(results[2].Err, context.DeadlineExceeded) {
		t.Fatalf("results[2].Err = %v, want DeadlineExceeded", results[2].Err)
	}
	if results[3].Err != nil || results[3].Status != http.StatusOK {
		t.Fatalf("results[3] = %+v, want 200 OK", results[3])
	}
}
```

## Run and Verify

```bash
go run . -workers 4 -timeout 2s https://go.dev https://pkg.go.dev
go test -race -v -cover ./...
```

## Check Yourself

1. Can you trace how every goroutine created inside `CheckAll` terminates on both normal completion and `Ctrl+C`?
2. Why does `checkOne` discard up to 1 MiB of `resp.Body` before closing it?
3. What happens if you omit the worker pool and launch `go checkOne(u)` for 50,000 URLs at once? (File descriptor exhaustion, DNS storm, and memory spikes.)

## Stretch Extensions

- Add `-json` output so results pipe cleanly into `jq`.
- Add retry-with-backoff for transient network errors (`net.Error` timeouts) and `429`/`503` responses.
- Add `-watch 30s` mode to continuously monitor endpoints and alert on state transitions.

## Related Chapters

- [Worker Pools](../11-concurrency-parallelism/44b-worker-pools.md)
- [Context Complete](../10-concurrency-ground-up/255-context-complete.md)
- [Testing Concurrent Code](../10-concurrency-ground-up/260-testing-concurrent-code.md)
- [Next Milestone: TCP Broadcast Chat Server](100w-tcp-chat-server.md)
