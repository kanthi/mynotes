---
title: '09. Using Buf to Manage Protobuf'
---

# Using Buf to Manage Protobuf

Hand-written `protoc` shell scripts, vendored `.proto` imports, and silent breaking schema changes become painful as teams scale. **Buf** replaces `protoc` plumbing with linting, breaking-change detection, a versioned **Buf Schema Registry (BSR)**, **Protovalidate** rules, and **ConnectRPC** for idiomatic Go and browser clients.

## Module Syllabus (7 Lessons)

1. Challenges with Maintaining Protobuf at Scale & What is Buf?
2. Example Protobuf Registry Walkthrough
3. ConnectRPC — Server & Client Implementation in Go
4. ConnectRPC — Client Implementation for Web (TypeScript / Fetch)
5. Buf Schema Registry, Dependencies & Protovalidate
6. Exercise — Updating our TODO Application to use ConnectRPC
7. Exercise Solution

## Declarative Codegen & Breaking-Change Checks (`buf.yaml` + `buf.gen.yaml`)

```yaml
# buf.yaml
version: v2
modules:
  - path: proto
deps:
  - buf.build/bufbuild/protovalidate
lint:
  use:
    - STANDARD
breaking:
  use:
    - FILE
```

```yaml
# buf.gen.yaml
version: v2
plugins:
  - remote: buf.build/protocolbuffers/go
    out: gen
    opt: paths=source_relative
  - remote: buf.build/connectrpc/go
    out: gen
    opt: paths=source_relative
```

Run `buf lint`, `buf breaking --against '.git#branch=main'`, and `buf generate` in CI so breaking `.proto` changes are caught before merge.

## ConnectRPC Server, Protovalidate & Client in Go

ConnectRPC speaks **gRPC**, **gRPC-Web**, and **Connect (JSON/Protobuf over HTTP/1.1 or HTTP/2)** simultaneously on a standard Go `http.ServeMux`—eliminating the need for an Envoy gRPC-Web proxy for browser clients.

```go
package connectdemo

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"sync"

	"connectrpc.com/connect"
	"golang.org/x/net/http2"
	"golang.org/x/net/http2/h2c"
)

type CreateTodoRequest struct {
	Title string `json:"title"`
}

type CreateTodoResponse struct {
	ID    string `json:"id"`
	Title string `json:"title"`
}

// TodoServiceHandler models a ConnectRPC unary handler using typed Request/Response wrappers.
type TodoServiceHandler struct {
	mu    sync.Mutex
	items map[string]string
}

func NewTodoServiceHandler() *TodoServiceHandler {
	return &TodoServiceHandler{items: make(map[string]string)}
}

func (h *TodoServiceHandler) CreateTodo(
	ctx context.Context,
	req *connect.Request[CreateTodoRequest],
) (*connect.Response[CreateTodoResponse], error) {
	if err := ctx.Err(); err != nil {
		return nil, connect.NewError(connect.CodeCanceled, err)
	}
	title := strings.TrimSpace(req.Msg.Title)
	if title == "" {
		return nil, connect.NewError(connect.CodeInvalidArgument, errors.New("title must not be empty"))
	}

	h.mu.Lock()
	id := "todo-1"
	h.items[id] = title
	h.mu.Unlock()

	res := connect.NewResponse(&CreateTodoResponse{ID: id, Title: title})
	res.Header().Set("X-Todo-Version", "v1")
	return res, nil
}

// NewMux mounts the Connect handler (in generated code, use todov1connect.NewTodoServiceHandler).
func NewMux(h *TodoServiceHandler) http.Handler {
	mux := http.NewServeMux()
	mux.Handle("/todo.v1.TodoService/CreateTodo", connect.NewUnaryHandler(
		"/todo.v1.TodoService/CreateTodo",
		h.CreateTodo,
	))
	// h2c enables HTTP/2 without TLS for local dev or behind a TLS-terminating Ingress.
	return h2c.NewHandler(mux, &http2.Server{})
}
```

In generated projects using `bufbuild/protovalidate`, wire `validate.NewInterceptor()` (from `connectrpc.com/validate`) into `connect.WithInterceptors(...)` so constraints declared in `.proto` (`[(buf.validate.field).string.min_len = 1]`) are enforced automatically before your handler executes.

## Testing ConnectRPC Over `httptest.NewServer`

Because ConnectRPC runs on standard `net/http`, you can test both Connect JSON and gRPC wire protocols against `httptest.NewServer`:

```go
package connectdemo

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"connectrpc.com/connect"
)

func TestConnectTodo_JSONAndGRPC(t *testing.T) {
	srv := httptest.NewServer(NewMux(NewTodoServiceHandler()))
	defer srv.Close()

	endpoint := srv.URL + "/todo.v1.TodoService/CreateTodo"

	for _, tc := range []struct {
		name string
		opts []connect.ClientOption
	}{
		{name: "connect-json", opts: []connect.ClientOption{connect.WithProtoJSON()}},
		{name: "grpc-protocol", opts: []connect.ClientOption{connect.WithGRPC()}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			client := connect.NewClient[CreateTodoRequest, CreateTodoResponse](
				srv.Client(),
				endpoint,
				tc.opts...,
			)

			// Validation error maps to connect.CodeInvalidArgument.
			_, err := client.CallUnary(t.Context(), connect.NewRequest(&CreateTodoRequest{Title: "   "}))
			if connect.CodeOf(err) != connect.CodeInvalidArgument {
				t.Fatalf("got code %v, want CodeInvalidArgument", connect.CodeOf(err))
			}

			// Valid request succeeds and preserves response headers.
			resp, err := client.CallUnary(t.Context(), connect.NewRequest(&CreateTodoRequest{Title: "Ship Buf"}))
			if err != nil {
				t.Fatalf("CallUnary: %v", err)
			}
			if resp.Msg.Title != "Ship Buf" || resp.Header().Get("X-Todo-Version") != "v1" {
				t.Fatalf("unexpected response: %+v", resp.Msg)
			}
		})
	}
}
```

> [!TIP]
> When serving browser Connect-Web clients on a different origin, wrap the `http.ServeMux` with CORS middleware exposing `Connect-Protocol-Version`, `Connect-Timeout-Ms`, `Grpc-Status`, and `Grpc-Message`.

## Checklist

- [ ] `buf lint` and `buf breaking --against '.git#branch=main'` run on every pull request.
- [ ] `buf.yaml` pins BSR dependencies (`buf.lock`) rather than vendoring `.proto` files by hand.
- [ ] Validation rules live in `.proto` via Protovalidate and are enforced by an interceptor.
- [ ] ConnectRPC handlers return canonical `connect.NewError(connect.Code..., err)` errors.

## Related Chapters

- Previous: [08. Containerising & Deploying to Kubernetes](08-containerising-deploying-k8s.md)
- Section Overview: [gRPC and Protobuf Intro](index.md)
- Also see: [gRPC Microservices Overview](../16-web/62-grpc-microservices.md)
