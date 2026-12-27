---
title: '006 Project 6: Mini Job Runner'
---

# 006 Build a Mini Job Runner with Retries

This project builds a small in-process job runner with retries and backoff.

```text
enqueue jobs -> workers pick jobs -> run handler -> retry on failure -> final status
```

## Full `main.go`

```go
package main

import (
	"context"
	"errors"
	"fmt"
	"math/rand/v2"
	"sync"
	"time"
)

type Job struct {
	ID       int
	Payload  string
	Attempts int
}

type Runner struct {
	workers int
	maxTry  int
	jobs    chan Job
}

func NewRunner(workers, maxTry, queueSize int) *Runner {
	return &Runner{
		workers: workers,
		maxTry:  maxTry,
		jobs:    make(chan Job, queueSize),
	}
}

func (r *Runner) Enqueue(ctx context.Context, j Job) bool {
	select {
	case <-ctx.Done():
		return false
	case r.jobs <- j:
		return true
	}
}

func process(ctx context.Context, j Job) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(100 * time.Millisecond):
		// Simulate intermittent failure.
		if rand.IntN(3) == 0 {
			return errors.New("temporary failure")
		}
		fmt.Printf("job %d ok payload=%q\n", j.ID, j.Payload)
		return nil
	}
}

func (r *Runner) Start(ctx context.Context) {
	var wg sync.WaitGroup
	for w := 1; w <= r.workers; w++ {
		wg.Add(1)
		go func(workerID int) {
			defer wg.Done()
			for {
				select {
				case <-ctx.Done():
					return
				case j := <-r.jobs:
					err := process(ctx, j)
					if err == nil {
						continue
					}

					j.Attempts++
					if j.Attempts < r.maxTry {
						backoff := time.Duration(j.Attempts*200) * time.Millisecond
						fmt.Printf("worker=%d retry job=%d attempt=%d err=%v\n", workerID, j.ID, j.Attempts, err)
						wg.Add(1)
						go func(retryJob Job, wait time.Duration) {
							defer wg.Done()
							timer := time.NewTimer(wait)
							defer timer.Stop()
							select {
							case <-ctx.Done():
							case <-timer.C:
								r.Enqueue(ctx, retryJob)
							}
						}(j, backoff)
					} else {
						fmt.Printf("worker=%d dead-letter job=%d err=%v\n", workerID, j.ID, err)
					}
				}
			}
		}(w)
	}

	wg.Wait()
}

func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	r := NewRunner(4, 4, 64)
	for i := 1; i <= 20; i++ {
		r.Enqueue(ctx, Job{ID: i, Payload: fmt.Sprintf("task-%d", i)})
	}

	r.Start(ctx)
}
```

## Run

```bash
go run .
```

## Stage 07 Upgrade: Persistent HTTP Task Queue with Status, Backoff & Metrics

Turn the in-memory runner into a restart-safe task queue service with:

- `POST /tasks` — submit a task and persist its `queued` state before returning `202 Accepted`.
- `GET /tasks/{id}` — inspect live status (`queued`, `running`, `succeeded`, `dead_letter`), attempts, and last error.
- `GET /metrics` — expose counters (`enqueued`, `succeeded`, `retried`, `dead_letter`) via `expvar` or JSON.
- **Restart recovery:** append every state transition to `tasks.jsonl`; on boot, replay the log and re-enqueue any task still in `queued` or `running` state so in-flight tasks survive a crash.

```go
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"math/rand/v2"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

type TaskStatus string

const (
	StatusQueued     TaskStatus = "queued"
	StatusRunning    TaskStatus = "running"
	StatusSucceeded  TaskStatus = "succeeded"
	StatusDeadLetter TaskStatus = "dead_letter"
)

type Task struct {
	ID          string     `json:"id"`
	Payload     string     `json:"payload"`
	Status      TaskStatus `json:"status"`
	Attempts    int        `json:"attempts"`
	MaxAttempts int        `json:"max_attempts"`
	LastError   string     `json:"last_error,omitempty"`
	UpdatedAt   time.Time  `json:"updated_at"`
}

type TaskQueue struct {
	mu      sync.RWMutex
	logFile *os.File
	tasks   map[string]Task
	nextID  atomic.Int64
	ready   chan string

	enqueued   atomic.Int64
	succeeded  atomic.Int64
	retried    atomic.Int64
	deadLetter atomic.Int64
}

func OpenTaskQueue(logPath string, buffer int) (*TaskQueue, []string, error) {
	f, err := os.OpenFile(logPath, os.O_CREATE|os.O_RDWR|os.O_APPEND, 0o644)
	if err != nil {
		return nil, nil, err
	}
	q := &TaskQueue{
		logFile: f,
		tasks:   make(map[string]Task),
		ready:   make(chan string, buffer),
	}

	var maxID int64
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		var t Task
		if err := json.Unmarshal(sc.Bytes(), &t); err != nil {
			break // stop at torn tail line
		}
		q.tasks[t.ID] = t
		if n, err := strconv.ParseInt(t.ID, 10, 64); err == nil && n > maxID {
			maxID = n
		}
	}
	if err := sc.Err(); err != nil {
		_ = f.Close()
		return nil, nil, err
	}
	q.nextID.Store(maxID)

	// Re-queue unfinished tasks from before the restart.
	var pending []string
	for id, t := range q.tasks {
		if t.Status == StatusQueued || t.Status == StatusRunning {
			t.Status = StatusQueued
			q.tasks[id] = t
			pending = append(pending, id)
		}
	}
	return q, pending, nil
}

func (q *TaskQueue) saveLocked(t Task) error {
	t.UpdatedAt = time.Now().UTC()
	b, err := json.Marshal(t)
	if err != nil {
		return err
	}
	if _, err := q.logFile.Write(append(b, '\n')); err != nil {
		return err
	}
	if err := q.logFile.Sync(); err != nil {
		return err
	}
	q.tasks[t.ID] = t
	return nil
}

func (q *TaskQueue) Submit(ctx context.Context, payload string, maxAttempts int) (Task, error) {
	if maxAttempts <= 0 {
		maxAttempts = 3
	}
	t := Task{
		ID:          strconv.FormatInt(q.nextID.Add(1), 10),
		Payload:     payload,
		Status:      StatusQueued,
		MaxAttempts: maxAttempts,
	}
	q.mu.Lock()
	err := q.saveLocked(t)
	q.mu.Unlock()
	if err != nil {
		return Task{}, err
	}
	q.enqueued.Add(1)

	select {
	case q.ready <- t.ID:
		return t, nil
	case <-ctx.Done():
		return t, ctx.Err()
	}
}

func (q *TaskQueue) Get(id string) (Task, bool) {
	q.mu.RLock()
	defer q.mu.RUnlock()
	t, ok := q.tasks[id]
	return t, ok
}

func (q *TaskQueue) RunWorkers(ctx context.Context, workers int, handler func(context.Context, Task) error) {
	var wg sync.WaitGroup
	for range workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				select {
				case <-ctx.Done():
					return
				case id := <-q.ready:
					q.execute(ctx, &wg, id, handler)
				}
			}
		}()
	}
	wg.Wait()
}

func (q *TaskQueue) execute(ctx context.Context, wg *sync.WaitGroup, id string, handler func(context.Context, Task) error) {
	q.mu.Lock()
	t, ok := q.tasks[id]
	if !ok {
		q.mu.Unlock()
		return
	}
	t.Status = StatusRunning
	t.Attempts++
	_ = q.saveLocked(t)
	q.mu.Unlock()

	err := handler(ctx, t)
	if err == nil {
		q.mu.Lock()
		t.Status = StatusSucceeded
		t.LastError = ""
		_ = q.saveLocked(t)
		q.mu.Unlock()
		q.succeeded.Add(1)
		return
	}

	if t.Attempts < t.MaxAttempts {
		q.mu.Lock()
		t.Status = StatusQueued
		t.LastError = err.Error()
		_ = q.saveLocked(t)
		q.mu.Unlock()
		q.retried.Add(1)

		// Exponential backoff with jitter: 200ms, 400ms, 800ms...
		base := time.Duration(200<<(t.Attempts-1)) * time.Millisecond
		jitter := time.Duration(rand.IntN(100)) * time.Millisecond
		wg.Add(1)
		go func(wait time.Duration) {
			defer wg.Done()
			timer := time.NewTimer(wait)
			defer timer.Stop()
			select {
			case <-ctx.Done():
			case <-timer.C:
				select {
				case q.ready <- id:
				case <-ctx.Done():
				}
			}
		}(base + jitter)
		return
	}

	q.mu.Lock()
	t.Status = StatusDeadLetter
	t.LastError = err.Error()
	_ = q.saveLocked(t)
	q.mu.Unlock()
	q.deadLetter.Add(1)
}

func (q *TaskQueue) Routes(ctx context.Context) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /tasks", func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Payload     string `json:"payload"`
			MaxAttempts int    `json:"max_attempts"`
		}
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil || req.Payload == "" {
			http.Error(w, "invalid payload", http.StatusBadRequest)
			return
		}
		t, err := q.Submit(ctx, req.Payload, req.MaxAttempts)
		if err != nil {
			http.Error(w, "queue unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_ = json.NewEncoder(w).Encode(t)
	})

	mux.HandleFunc("GET /tasks/{id}", func(w http.ResponseWriter, r *http.Request) {
		t, ok := q.Get(r.PathValue("id"))
		if !ok {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(t)
	})

	mux.HandleFunc("GET /metrics", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]int64{
			"enqueued":    q.enqueued.Load(),
			"succeeded":   q.succeeded.Load(),
			"retried":     q.retried.Load(),
			"dead_letter": q.deadLetter.Load(),
		})
	})
	return mux
}

func runHTTPQueue() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	q, recovered, err := OpenTaskQueue("tasks.jsonl", 256)
	if err != nil {
		log.Fatal(err)
	}
	defer q.logFile.Close()

	for _, id := range recovered {
		q.ready <- id
	}

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		q.RunWorkers(ctx, 4, func(ctx context.Context, t Task) error {
			if rand.IntN(3) == 0 {
				return errors.New("upstream 503")
			}
			return nil
		})
	}()

	srv := &http.Server{
		Addr:              ":8082",
		Handler:           q.Routes(ctx),
		ReadHeaderTimeout: 5 * time.Second,
	}
	go func() {
		<-ctx.Done()
		shutCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutCtx)
	}()

	fmt.Println("task queue listening on :8082")
	if err := srv.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
	wg.Wait()
}
```

> [!TIP]
> Load-test `POST /tasks` with `hey -n 500 -c 20 -m POST -H "Content-Type: application/json" -d '{"payload":"resize-img"}' http://127.0.0.1:8082/tasks`, kill the process mid-run with `Ctrl+C`, restart it, and inspect `GET /tasks/1` and `GET /metrics` to confirm unfinished tasks resume automatically.

## What to Extend

1. Persistent queue storage.
2. Dead-letter queue file.
3. Metrics endpoint (`/metrics`) with processing stats.

## Step-by-Step Explanation

1. Model jobs, workers, and outputs explicitly.
2. Bound concurrency using worker pools and buffered channels.
3. Use `sync.WaitGroup` for lifecycle control.
4. Aggregate worker results in one place.
5. Verify behavior under both normal and failure paths.

## Code Anatomy

- Producer pushes jobs into a channel.
- Workers consume jobs and emit results.
- Aggregator merges results and prints summary.

## Learning Goals

- Build leak-free goroutine patterns.
- Balance throughput and resource limits.
- Understand fan-out/fan-in architecture.
