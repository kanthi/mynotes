---
title: '07. Testing gRPC Services'
---

# Testing gRPC Services

Test gRPC services at three layers: manual exploratory calls with **Postman** or **`grpcurl`**, fast **unit tests** directly on handler methods, and **in-process end-to-end tests** over `bufconn` that exercise serialization, interceptors, metadata, and streaming without touching host TCP ports.

## Module Syllabus (8 Lessons)

1. Making gRPC Requests via Postman
2. Making gRPC Requests via `grpcurl`
3. Creating Unit Tests for RPCs — Part 1 (Unary)
4. Creating Unit Tests for RPCs — Part 2 (Streaming)
5. Creating Integration/End-to-End Tests (Unary)
6. Creating Integration/End-to-End Tests (Streaming)
7. Exercise — Adding Unit Tests to our TODO Application
8. Exercise Solution

## Exploratory Testing with `grpcurl`

When server reflection (`reflection.Register(srv)`) is enabled in development, `grpcurl` can list services and invoke RPCs directly from the terminal:

```bash
# List services exposed on localhost:50051
grpcurl -plaintext localhost:50051 list

# Invoke a unary RPC with JSON input and metadata header
grpcurl -plaintext \
  -H 'authorization: Bearer dev-token' \
  -d '{"title": "Ship gRPC tests"}' \
  localhost:50051 todo.v1.TodoService/CreateTodo
```

> [!TIP]
> Gate `reflection.Register(srv)` behind a dev flag or internal admin port if your `.proto` schema contains internal-only admin RPCs you do not want public callers enumerating.

## In-Process E2E Testing with `bufconn`

`google.golang.org/grpc/test/bufconn` creates an in-memory `net.Listener` so your test runs a real `grpc.Server` and `grpc.ClientConn` (including interceptors, metadata, status codes, and streaming) with zero port conflicts and deterministic teardown.

```go
package todo_test

import (
	"context"
	"net"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/status"
	"google.golang.org/grpc/test/bufconn"
)

func startBufconnServer(t *testing.T, register func(*grpc.Server)) *grpc.ClientConn {
	t.Helper()
	lis := bufconn.Listen(1 << 20) // 1 MiB in-memory buffer
	srv := grpc.NewServer()
	register(srv)

	go func() {
		_ = srv.Serve(lis)
	}()
	t.Cleanup(func() {
		srv.GracefulStop()
		_ = lis.Close()
	})

	conn, err := grpc.NewClient(
		"passthrough:///bufnet",
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return lis.DialContext(ctx)
		}),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		t.Fatalf("dial bufconn: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return conn
}

func TestHealthCheck_Bufconn(t *testing.T) {
	conn := startBufconnServer(t, func(s *grpc.Server) {
		hs := health.NewServer()
		hs.SetServingStatus("todo.v1.TodoService", healthpb.HealthCheckResponse_SERVING)
		healthpb.RegisterHealthServer(s, hs)
	})

	client := healthpb.NewHealthClient(conn)
	ctx, cancel := context.WithTimeout(t.Context(), time.Second)
	defer cancel()

	resp, err := client.Check(ctx, &healthpb.HealthCheckRequest{Service: "todo.v1.TodoService"})
	if err != nil {
		t.Fatalf("health check failed: %v", err)
	}
	if resp.GetStatus() != healthpb.HealthCheckResponse_SERVING {
		t.Fatalf("got status %v, want SERVING", resp.GetStatus())
	}

	// Assert canonical gRPC status code on unknown service.
	_, err = client.Check(ctx, &healthpb.HealthCheckRequest{Service: "missing.Service"})
	if got := status.Code(err); got != codes.NotFound {
		t.Fatalf("got code %v, want NotFound", got)
	}
}
```

## Unit Testing Streaming Handlers Without a Network

For pure unit tests of streaming handlers, pass a lightweight fake stream struct that embeds `grpc.ServerStream` (or the typed stream interface), honors `Context()`, buffers sent messages, and feeds preloaded requests until returning `io.EOF`:

```go
package todo_test

import (
	"context"
	"io"
	"testing"
)

type Chunk struct{ Data []byte }
type UploadSummary struct{ TotalBytes int }

type UploadStream interface {
	Recv() (*Chunk, error)
	SendAndClose(*UploadSummary) error
	Context() context.Context
}

func HandleUpload(stream UploadStream) error {
	var total int
	for {
		if err := stream.Context().Err(); err != nil {
			return err
		}
		chunk, err := stream.Recv()
		if err == io.EOF {
			return stream.SendAndClose(&UploadSummary{TotalBytes: total})
		}
		if err != nil {
			return err
		}
		total += len(chunk.Data)
	}
}

type fakeUploadStream struct {
	ctx    context.Context
	chunks []*Chunk
	idx    int
	result *UploadSummary
}

func (f *fakeUploadStream) Context() context.Context { return f.ctx }

func (f *fakeUploadStream) Recv() (*Chunk, error) {
	if f.idx >= len(f.chunks) {
		return nil, io.EOF
	}
	c := f.chunks[f.idx]
	f.idx++
	return c, nil
}

func (f *fakeUploadStream) SendAndClose(s *UploadSummary) error {
	f.result = s
	return nil
}

func TestHandleUpload_Unit(t *testing.T) {
	stream := &fakeUploadStream{
		ctx:    t.Context(),
		chunks: []*Chunk{{Data: []byte("abc")}, {Data: []byte("defg")}},
	}
	if err := HandleUpload(stream); err != nil {
		t.Fatalf("HandleUpload: %v", err)
	}
	if stream.result == nil || stream.result.TotalBytes != 7 {
		t.Fatalf("got summary %+v, want TotalBytes=7", stream.result)
	}
}
```

## Benchmarking Unary RPC Throughput Over `bufconn`

```go
func BenchmarkHealthRPC_Bufconn(b *testing.B) {
	lis := bufconn.Listen(1 << 20)
	srv := grpc.NewServer()
	hs := health.NewServer()
	hs.SetServingStatus("", healthpb.HealthCheckResponse_SERVING)
	healthpb.RegisterHealthServer(srv, hs)
	go func() { _ = srv.Serve(lis) }()
	defer func() {
		srv.GracefulStop()
		_ = lis.Close()
	}()

	conn, err := grpc.NewClient(
		"passthrough:///bufnet",
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return lis.DialContext(ctx)
		}),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatal(err)
	}
	defer conn.Close()

	client := healthpb.NewHealthClient(conn)
	req := &healthpb.HealthCheckRequest{}
	b.ReportAllocs()
	for b.Loop() {
		if _, err := client.Check(b.Context(), req); err != nil {
			b.Fatal(err)
		}
	}
}
```

## Checklist

- [ ] Unary and streaming tests assert exact `status.Code(err)` values, not string substrings.
- [ ] `bufconn` tests wire the exact same server interceptors (auth, recovery, logging) used in `main.go`.
- [ ] Streaming unit tests cover `io.EOF`, mid-stream error, and `ctx.Done()` cancellation.
- [ ] All tests pass under `go test -race ./...`.

## Related Chapters

- Previous: [06. Client Service Config & Load Balancing](06-client-service-config-lb.md)
- Next: [08. Containerising & Deploying to Kubernetes](08-containerising-deploying-k8s.md)
- Book foundations: [Testing Fundamentals](../06-testing/36-testing-fundamentals.md)
