---
title: '01. Introduction to Protobuf, gRPC & Protoc'
---

# Introduction to Protobuf, gRPC & Protoc

**Protocol Buffers (Protobuf)** is a strongly typed, schema-first binary serialization format; **gRPC** pairs Protobuf with HTTP/2 multiplexing, deadlines, and code-generated clients and servers across languages.

## Module Syllabus (4 Lessons)

1. What are Protocol Buffers and What are the Benefits?
2. What is gRPC?
3. Types of gRPC APIs
4. `protoc` Tool & Generating Code

## Why Protobuf + gRPC?

- **Compact binary wire format:** Field tags (`1`, `2`, `3`) replace repeated JSON key strings, cutting payload size and CPU serialization cost.
- **Explicit schema contracts:** `.proto` files act as the single source of truth across Go, TypeScript, Python, Rust, and Java services.
- **HTTP/2 transport:** Native header compression (HPACK), multiplexed streams over a single TCP connection, and first-class cancellation/deadlines.

## Designing Backward-Compatible `.proto` Contracts

A production `.proto` contract uses explicit package versioning (`v1`), `UNSPECIFIED = 0` enums, `reserved` tags for retired fields, and standard well-known types (`google/protobuf/timestamp.proto`):

```protobuf
syntax = "proto3";

package todo.v1;

option go_package = "example.com/todogrpc/gen/todo/v1;todov1";

import "google/protobuf/timestamp.proto";

enum Priority {
  PRIORITY_UNSPECIFIED = 0;
  PRIORITY_LOW = 1;
  PRIORITY_HIGH = 2;
}

message Todo {
  reserved 4, 5;          // Never reuse retired field numbers.
  reserved "legacy_note"; // Prevent accidental name reuse.

  string id = 1;
  string title = 2;
  bool done = 3;
  Priority priority = 6;
  google.protobuf.Timestamp created_at = 7;
  optional string assignee = 8; // Explicit presence tracking in proto3.
}
```

| Schema Change | Safe? | Reason |
|---------------|-------|--------|
| Add a new field with a fresh tag number | Yes | Old readers skip unknown tag numbers automatically |
| Rename a field (keeping the same tag number) | Yes (wire), Caution (JSON) | Binary wire format uses field numbers, not names |
| Change a field number or reuse a deleted tag | **No** | Silently corrupts or misinterprets old wire payloads |
| Change `int32` to `string` on the same tag | **No** | Incompatible wire type (Varint vs Length-delimited) |

## The Four Types of gRPC APIs

| RPC Type | Signature in `.proto` | Use Case |
|----------|----------------------|----------|
| **Unary** | `rpc GetTodo(GetTodoRequest) returns (GetTodoResponse)` | Standard request/response |
| **Server Streaming** | `rpc WatchTodos(WatchRequest) returns (stream TodoEvent)` | Live feeds, log tails, paginated result streams |
| **Client Streaming** | `rpc UploadFile(stream Chunk) returns (UploadSummary)` | Large file uploads, batched telemetry ingestion |
| **Bi-Directional Streaming** | `rpc Chat(stream ChatMsg) returns (stream ChatMsg)` | Interactive chat, real-time collaborative sessions |

## Generating Go Code with `protoc`

Install the Go compiler plugins (`protoc-gen-go` and `protoc-gen-go-grpc`) and generate stubs from your `.proto` contract:

```bash
go install google.golang.org/protobuf/cmd/protoc-gen-go@latest
go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@latest

protoc \
  --go_out=. --go_opt=paths=source_relative \
  --go-grpc_out=. --go-grpc_opt=paths=source_relative \
  proto/todo/v1/todo.proto
```

This produces two files:
- `todo.pb.go` — Go structs and binary marshalling/unmarshalling for messages.
- `todo_grpc.pb.go` — `TodoServiceClient` interface and `TodoServiceServer` interface (plus `UnimplementedTodoServiceServer` for forward compatibility).

## Wire Encoding & Marshalling Benchmark in Go

Unlike `encoding/json`, Protobuf encodes field tags + wire types (`protowire`) without reflection on generated messages. You can test deterministic round-tripping with `proto.Equal` and measure wire size and allocation savings directly:

```go
package wirebench

import (
	"encoding/json"
	"testing"

	"google.golang.org/protobuf/encoding/protowire"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"
)

type jsonTodo struct {
	ID       string `json:"id"`
	Title    string `json:"title"`
	Done     bool   `json:"done"`
	Priority int    `json:"priority"`
}

func TestProtoTimestampRoundTrip(t *testing.T) {
	orig := timestamppb.Now()
	wire, err := proto.Marshal(orig)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	var decoded timestamppb.Timestamp
	if err := proto.Unmarshal(wire, &decoded); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if !proto.Equal(orig, &decoded) {
		t.Fatalf("round-trip mismatch: got %v, want %v", &decoded, orig)
	}
}

func TestProtowireTagPacking(t *testing.T) {
	var b []byte
	b = protowire.AppendTag(b, 1, protowire.BytesType)
	b = protowire.AppendString(b, "todo-42")
	b = protowire.AppendTag(b, 3, protowire.VarintType)
	b = protowire.AppendVarint(b, 1)

	if len(b) >= len(`{"id":"todo-42","done":true}`) {
		t.Fatalf("expected compact wire payload, got %d bytes", len(b))
	}
}

func BenchmarkMarshalJSONvsProto(b *testing.B) {
	j := jsonTodo{ID: "todo-42", Title: "Verify wire compactness", Done: false, Priority: 2}
	ts := timestamppb.Now()

	b.Run("json", func(b *testing.B) {
		b.ReportAllocs()
		for b.Loop() {
			if _, err := json.Marshal(j); err != nil {
				b.Fatal(err)
			}
		}
	})
	b.Run("protobuf", func(b *testing.B) {
		b.ReportAllocs()
		for b.Loop() {
			if _, err := proto.Marshal(ts); err != nil {
				b.Fatal(err)
			}
		}
	})
}
```

## Checklist

- [ ] Every `.proto` package has a major version suffix (`todo.v1`) and explicit `option go_package`.
- [ ] Every `enum` starts with `<ENUM_NAME>_UNSPECIFIED = 0`.
- [ ] Removed fields reserve both their field numbers and field names (`reserved`).
- [ ] Generated `*.pb.go` files use `paths=source_relative` or a single consistent `buf.gen.yaml` output layout.

## Related Chapters

- Next: [02. Building a Simple gRPC Service](02-simple-grpc-service.md)
- Also see: [09. Using Buf to Manage Protobuf](09-buf-and-connectrpc.md)
