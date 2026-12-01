---
title: 'Design Lab: Distributed Workflow & Job Scheduler (Temporal / Airflow Style)'
---

# Design Lab: Distributed Workflow & Job Scheduler (Temporal / Airflow Style)

Build a Go distributed Directed Acyclic Graph (DAG) workflow engine that orchestrates multi-step pipelines (ETL, order fulfillment, ML training, infrastructure provisioning) across unreliable workers. The core invariant is **crash-safe progress with fenced completion**: if Worker A stalls mid-task, its lease expires, Worker B claims a new `fencing_token = N + 1`, and a late completion from Worker A is rejected before it can corrupt downstream DAG tasks.

![Distributed workflow and DAG scheduler architecture showing workflow submission, PostgreSQL state and lease store, SKIP LOCKED dispatcher, heartbeating activity workers with fencing tokens, and dead-letter queue](../../../images/diagram-go-workflow-scheduler.svg)

## Architecture, DAG invariants, and PostgreSQL schema

A workflow is a DAG of tasks where each node transitions through `BLOCKED -> READY -> RUNNING -> SUCCEEDED | FAILED (DLQ)`. A node unlocks (`BLOCKED -> READY`) the moment **every** upstream dependency reaches `SUCCEEDED`.

### Authoritative schema (`migrations/001_workflows.sql`)

```sql
CREATE TABLE workflows (
    id              UUID PRIMARY KEY,
    idempotency_key TEXT UNIQUE NOT NULL,
    status          TEXT NOT NULL DEFAULT 'RUNNING', -- RUNNING | SUCCEEDED | FAILED
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE dag_tasks (
    id            UUID PRIMARY KEY,
    workflow_id   UUID NOT NULL REFERENCES workflows(id),
    name          TEXT NOT NULL,
    deps          TEXT[] NOT NULL DEFAULT '{}',
    status        TEXT NOT NULL DEFAULT 'BLOCKED', -- BLOCKED | READY | RUNNING | SUCCEEDED | DLQ
    attempt       INT NOT NULL DEFAULT 0,
    max_attempts  INT NOT NULL DEFAULT 3,
    fencing_token BIGINT NOT NULL DEFAULT 0,
    lease_until   TIMESTAMPTZ,
    next_run_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    output_json   JSONB,
    last_error    TEXT NOT NULL DEFAULT '',
    UNIQUE (workflow_id, name)
);

CREATE INDEX idx_dag_ready ON dag_tasks (next_run_at) WHERE status = 'READY';
```

### Claiming and completing with fencing tokens

Workers claim due tasks with `FOR UPDATE SKIP LOCKED`, incrementing `fencing_token = fencing_token + 1` and setting `lease_until = now() + interval '30 seconds'`. While executing a long activity, the worker extends `lease_until` via periodic heartbeats. When finishing, the completion query checks `WHERE id = $1 AND status = 'RUNNING' AND fencing_token = $2`—making split-brain zombie completions impossible!

## Complete runnable Go example: DAG scheduler, worker leases, and zombie-fencing simulator

Save as `main.go` and run `go run .` to see topological scheduling, simulated worker crash + lease expiry, fencing-token rejection of a zombie worker, and successful DAG completion:

```go
package main

import (
	"errors"
	"fmt"
	"sync"
	"time"
)

type Status string

const (
	Blocked   Status = "BLOCKED"
	Ready     Status = "READY"
	Running   Status = "RUNNING"
	Succeeded Status = "SUCCEEDED"
	DLQ       Status = "DLQ"
)

type Task struct {
	Name         string
	Deps         []string
	Status       Status
	Attempt      int
	MaxAttempts  int
	FencingToken int64
	LeaseUntil   time.Time
	Output       string
}

type Scheduler struct {
	mu    sync.Mutex
	tasks map[string]*Task
}

func NewScheduler(defs []*Task) *Scheduler {
	m := make(map[string]*Task, len(defs))
	for _, t := range defs {
		if len(t.Deps) == 0 {
			t.Status = Ready
		} else {
			t.Status = Blocked
		}
		if t.MaxAttempts == 0 {
			t.MaxAttempts = 3
		}
		m[t.Name] = t
	}
	return &Scheduler{tasks: m}
}

// ReapExpiredLeases resets crashed RUNNING tasks back to READY (or DLQ).
func (s *Scheduler) ReapExpiredLeases(now time.Time) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	reaped := 0
	for _, t := range s.tasks {
		if t.Status == Running && !now.Before(t.LeaseUntil) {
			if t.Attempt >= t.MaxAttempts {
				t.Status = DLQ
			} else {
				t.Status = Ready
			}
			reaped++
		}
	}
	return reaped
}

// Claim leases one READY task and increments its monotonic fencing token.
func (s *Scheduler) Claim(now time.Time, leaseTTL time.Duration) (name string, token int64, ok bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, t := range s.tasks {
		if t.Status == Ready {
			t.Status = Running
			t.Attempt++
			t.FencingToken++
			t.LeaseUntil = now.Add(leaseTTL)
			return t.Name, t.FencingToken, true
		}
	}
	return "", 0, false
}

var ErrStaleFence = errors.New("stale fencing token: task was reclaimed by another worker")

// Complete commits task output ONLY if the caller still holds the current fencing token,
// then unlocks downstream DAG tasks whose dependencies have all succeeded.
func (s *Scheduler) Complete(name string, token int64, output string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	t, ok := s.tasks[name]
	if !ok || t.Status != Running || t.FencingToken != token {
		return ErrStaleFence
	}
	t.Status = Succeeded
	t.Output = output

	// Unlock downstream tasks whose upstream dependencies are all SUCCEEDED.
	for _, cand := range s.tasks {
		if cand.Status != Blocked {
			continue
		}
		allDone := true
		for _, dep := range cand.Deps {
			if s.tasks[dep].Status != Succeeded {
				allDone = false
				break
			}
		}
		if allDone {
			cand.Status = Ready
		}
	}
	return nil
}

func main() {
	sched := NewScheduler([]*Task{
		{Name: "extract"},
		{Name: "transform_a", Deps: []string{"extract"}},
		{Name: "transform_b", Deps: []string{"extract"}},
		{Name: "load", Deps: []string{"transform_a", "transform_b"}},
	})

	now := time.Now()
	// 1. Worker A claims "extract" with fencing token 1, then hangs past lease expiry.
	name, tokA, _ := sched.Claim(now, 10*time.Second)
	fmt.Printf("Worker A claimed %s (token=%d)\n", name, tokA)

	// 2. Clock advances 15s; reaper reclaims expired lease and Worker B gets token 2.
	now = now.Add(15 * time.Second)
	fmt.Printf("Reaped expired leases: %d\n", sched.ReapExpiredLeases(now))
	nameB, tokB, _ := sched.Claim(now, 10*time.Second)
	fmt.Printf("Worker B claimed %s (token=%d)\n", nameB, tokB)

	// 3. Zombie Worker A wakes up and tries to commit with stale token 1 -> rejected!
	fmt.Println("Zombie Worker A commit:", sched.Complete(name, tokA, "stale"))
	fmt.Println("Worker B commit:", sched.Complete(nameB, tokB, "clean-extract"))

	// 4. Drain remaining unlocked DAG tasks (transform_a, transform_b -> load).
	for {
		n, tok, ok := sched.Claim(now, 10*time.Second)
		if !ok {
			break
		}
		_ = sched.Complete(n, tok, "ok")
		fmt.Printf("Completed DAG task: %s (token=%d)\n", n, tok)
	}
}
```

**Expected output:**

```text
Worker A claimed extract (token=1)
Reaped expired leases: 1
Worker B claimed extract (token=2)
Zombie Worker A commit: stale fencing token: task was reclaimed by another worker
Worker B commit: <nil>
Completed DAG task: transform_a (token=1)
Completed DAG task: transform_b (token=1)
Completed DAG task: load (token=1)
```

## Trade-offs and acceptance drills

- **SQL `SKIP LOCKED` scheduler vs. Temporal**: A PostgreSQL DAG scheduler handles thousands of workflows/sec with zero extra infrastructure; graduate to [Temporal](../../32-databases-and-architecture/04-durable-workflows-temporal.md) when you need multi-week sleeps, human-in-the-loop signals, and deterministic code-as-workflow replay.
- **Drills (`go test -race ./...`)**: Test cycle detection on DAG submission, zombie fencing-token rejection, diamond-DAG fan-in (`load` must not unlock until *both* `transform_a` and `transform_b` succeed), and single-node DLQ replay without re-executing `extract`.

## Reference materials

- [PostgreSQL `FOR UPDATE SKIP LOCKED` Queue Pattern](https://neon.com/guides/queue-system)
- [Durable workflows with Temporal](../../32-databases-and-architecture/04-durable-workflows-temporal.md)
- [Migrations and SQL job queues](../../32-databases-and-architecture/02-migrations-and-sql-queues.md)
