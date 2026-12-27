---
title: '020 Project 20: KV HTTP Store'
---

# 020 Build a Key-Value HTTP Store

A single-process teaching service with CRUD endpoints and periodic snapshots. The durability limits are examined in the distribution extension below.

```text
HTTP API <-> in-memory map + mutex <-> snapshot.json
```

## Full `main.go`

```go
package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
	"sync"
	"time"
)

type store struct {
	mu sync.RWMutex
	m  map[string]string
}

func (s *store) load(path string) {
	b, err := os.ReadFile(path)
	if err != nil {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	_ = json.Unmarshal(b, &s.m)
}

func (s *store) save(path string) error {
	s.mu.RLock()
	defer s.mu.RUnlock()
	b, err := json.MarshalIndent(s.m, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, b, 0o644)
}

func main() {
	s := &store{m: map[string]string{}}
	snap := "snapshot.json"
	s.load(snap)

	go func() {
		t := time.NewTicker(10 * time.Second)
		defer t.Stop()
		for range t.C {
			_ = s.save(snap)
		}
	}()

	mux := http.NewServeMux()
	mux.HandleFunc("PUT /kv/{key}", func(w http.ResponseWriter, r *http.Request) {
		key := r.PathValue("key")
		var body struct {
			Value string `json:"value"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			http.Error(w, "bad json", http.StatusBadRequest)
			return
		}
		s.mu.Lock()
		s.m[key] = body.Value
		s.mu.Unlock()
		w.WriteHeader(http.StatusNoContent)
	})

	mux.HandleFunc("GET /kv/{key}", func(w http.ResponseWriter, r *http.Request) {
		key := r.PathValue("key")
		s.mu.RLock()
		v, ok := s.m[key]
		s.mu.RUnlock()
		if !ok {
			http.NotFound(w, r)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]string{"key": key, "value": v})
	})

	mux.HandleFunc("DELETE /kv/{key}", func(w http.ResponseWriter, r *http.Request) {
		key := r.PathValue("key")
		s.mu.Lock()
		delete(s.m, key)
		s.mu.Unlock()
		w.WriteHeader(http.StatusNoContent)
	})

	mux.HandleFunc("GET /kv", func(w http.ResponseWriter, r *http.Request) {
		s.mu.RLock()
		defer s.mu.RUnlock()
		_ = json.NewEncoder(w).Encode(s.m)
	})

	log.Println("listening :8081")
	log.Fatal(http.ListenAndServe(":8081", mux))
}
```

## Run

```bash
go run .
curl -X PUT localhost:8081/kv/name -d '{"value":"king"}' -H 'content-type: application/json'
curl localhost:8081/kv/name
```

## Stage 07 Upgrade: Append-Only Log, Crash Recovery & Compaction

The periodic `snapshot.json` starter above loses up to 10 seconds of acknowledged writes on a crash. To make every acknowledged `PUT` and `DELETE` survive a restart — and bound disk growth over time — replace periodic snapshots with an **append-only log (AOL)** and **atomic log compaction**.

![Append-Only KV Store: Write Path & Atomic Compaction](../../images/diagram-go-kv-append-log-compaction.svg)

### Durable Log Engine (`logstore.go`)

Each mutation appends one JSON line (`set` or `del`), calls `file.Sync()` before returning `nil`, and updates the in-memory map. On startup, `OpenLogStore` replays the log sequentially (ignoring an incomplete trailing line torn by a crash). Calling `Compact()` writes only currently live keys to a sibling temporary file, fsyncs both the file and its parent directory, and atomically replaces `kv.log` via `os.Rename`.

```go
package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
)

type logRecord struct {
	Op    string `json:"op"` // "set" or "del"
	Key   string `json:"k"`
	Value string `json:"v,omitempty"`
}

type LogStore struct {
	mu   sync.RWMutex
	path string
	file *os.File
	data map[string]string
}

func OpenLogStore(path string) (*LogStore, error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR|os.O_APPEND, 0o644)
	if err != nil {
		return nil, fmt.Errorf("open log %s: %w", path, err)
	}

	s := &LogStore{
		path: path,
		file: f,
		data: make(map[string]string),
	}
	if err := s.replay(); err != nil {
		_ = f.Close()
		return nil, err
	}
	return s, nil
}

func (s *LogStore) replay() error {
	if _, err := s.file.Seek(0, 0); err != nil {
		return fmt.Errorf("seek log: %w", err)
	}
	sc := bufio.NewScanner(s.file)
	sc.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	for sc.Scan() {
		line := sc.Bytes()
		if len(line) == 0 {
			continue
		}
		var rec logRecord
		if err := json.Unmarshal(line, &rec); err != nil {
			// A crash mid-write can leave a torn final line; stop replay here.
			break
		}
		switch rec.Op {
		case "set":
			s.data[rec.Key] = rec.Value
		case "del":
			delete(s.data, rec.Key)
		}
	}
	return sc.Err()
}

func (s *LogStore) Set(key, val string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.appendRecord(logRecord{Op: "set", Key: key, Value: val}); err != nil {
		return err
	}
	s.data[key] = val
	return nil
}

func (s *LogStore) Delete(key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.appendRecord(logRecord{Op: "del", Key: key}); err != nil {
		return err
	}
	delete(s.data, key)
	return nil
}

func (s *LogStore) Get(key string) (string, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	v, ok := s.data[key]
	return v, ok
}

func (s *LogStore) appendRecord(rec logRecord) error {
	b, err := json.Marshal(rec)
	if err != nil {
		return err
	}
	b = append(b, '\n')
	if _, err := s.file.Write(b); err != nil {
		return err
	}
	return s.file.Sync()
}

// Compact rewrites only live keys to a temporary log, fsyncs file + directory,
// and atomically swaps it over the active log.
func (s *LogStore) Compact() error {
	s.mu.Lock()
	defer s.mu.Unlock()

	dir := filepath.Dir(s.path)
	tmp, err := os.CreateTemp(dir, ".kv-compact-*.tmp")
	if err != nil {
		return fmt.Errorf("create compact tmp: %w", err)
	}
	tmpPath := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpPath)
		}
	}()

	bw := bufio.NewWriter(tmp)
	for k, v := range s.data {
		b, err := json.Marshal(logRecord{Op: "set", Key: k, Value: v})
		if err != nil {
			_ = tmp.Close()
			return err
		}
		if _, err := bw.Write(append(b, '\n')); err != nil {
			_ = tmp.Close()
			return err
		}
	}
	if err := bw.Flush(); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}

	if err := s.file.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpPath, s.path); err != nil {
		return err
	}
	cleanup = false

	// Fsync directory so the renamed directory entry is durable on power loss.
	if d, err := os.Open(dir); err == nil {
		_ = d.Sync()
		_ = d.Close()
	}

	reopened, err := os.OpenFile(s.path, os.O_CREATE|os.O_RDWR|os.O_APPEND, 0o644)
	if err != nil {
		return err
	}
	s.file = reopened
	return nil
}

func (s *LogStore) Close() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.file == nil {
		return nil
	}
	err := errors.Join(s.file.Sync(), s.file.Close())
	s.file = nil
	return err
}
```

Wire `POST /kv/_compact` to `s.Compact()` on your HTTP mux, write 5,000 updates to the same 10 keys, and watch `kv.log` shrink from megabytes back down to 10 lines while preserving every live value across restarts. For binary CRC-32C framing, segmented logs, and torn-sector crash tests, see [A Corruption-Proof Write-Ahead Log](../17-systems-programming/142b-write-ahead-log.md).

## Step-by-Step Explanation

1. Define request and response contracts first.
2. Validate inbound input before doing any state changes.
3. Keep handler logic short and move reusable logic into helper functions.
4. Add timeouts and clear error paths.
5. Return consistent responses and status codes.

## Code Anatomy

- Handlers parse input, call domain logic, write response.
- Shared state uses synchronization where needed.
- Transport concerns stay separate from business rules.

## Learning Goals

- Build reliable service endpoints in Go.
- Understand API ergonomics and operational safety.
- Prepare code structure for tests and persistence later.

## Distributed-store design extension

The snapshot build is a single-node teaching service. Its ten-second snapshots can lose recently acknowledged writes; direct snapshot overwrite can leave an incomplete file after a crash. Define those limits before adding replicas. Improve local persistence first with framed WAL records, checksums, a sync/acknowledgment policy, and temporary-file snapshot publication. The [WAL chapter](../17-systems-programming/142b-write-ahead-log.md) provides the recovery exercise.

Define `Put(key, value, expectedVersion)` and return a new version. Conditional updates prevent lost read-modify-write operations. Set maximum key/value sizes and use tombstones so a deleted key cannot reappear from an old replica.

Use [consistent hashing](../18-distributed-infra/150b-consistent-hashing.md) for ownership and choose replicas on distinct physical nodes. Track membership epochs and migration checkpoints. A cache ring does not itself replicate writes, elect a leader, or settle concurrent conflicting values.

Choose and name a consistency contract. A leader-based single-key store can serialize writes through one fenced owner; stale follower reads need an explicit policy. A leaderless quorum design needs version/conflict handling, read/write protocols, and repair. `R + W > N` gives quorum overlap only under its assumptions; it does not by itself guarantee linearizability, especially with sloppy quorums, concurrent writes, or changing membership.

**Build milestones:** durable single-node PUT/GET/DELETE; versioned compare-and-set; ownership-aware routing; then replicated recovery using a proven coordination mechanism or a clearly limited simulator. Keep the HTTP adapter separate from the storage state machine.

**Acceptance evidence:** crash before and after acknowledgment, replay a torn WAL tail, race conditional writes, remove an owner, and reconnect a stale replica after deletion. The test must demonstrate the stated durability and consistency behavior, including explicit unavailability when the write policy cannot be met. Record recovery time, stale reads, repair backlog, and key movement during membership change.
