---
title: '04. Durable Workflows with Temporal'
---

# Durable Workflows with Temporal

Hand-rolled [Sagas and Process Managers](../29-event-driven-dev/20-sagas-and-process-managers.md) work well for 2–4 step flows, but long-running workflows with timers, human approvals, retries, and compensations across days or weeks are far simpler with a **durable execution engine** like **Temporal**.

## How Durable Execution Works

```text
Starter / API  ──► Temporal Server (Event History Log)
                         │
                         ▼  (Task Queue poll)
                   Go Worker Pool
                     ├── Workflow fn  (deterministic replay, timers, signals)
                     └── Activities   (HTTP/DB side effects, retries, heartbeats)
```

- **Workflows** are deterministic Go functions whose execution history is persisted as an event log. If a worker crashes mid-workflow, another worker replays the history and resumes at the exact line where it left off.
- **Activities** perform all non-deterministic side effects (HTTP calls, DB writes, emails) with automatic configurable retries and heartbeats.

## Workflow with Compensating Rollback (Saga) and Signal Approval

```go
package vipbooking

import (
	"context"
	"errors"
	"time"

	"go.temporal.io/sdk/activity"
	"go.temporal.io/sdk/temporal"
	"go.temporal.io/sdk/workflow"
)

const (
	TaskQueue       = "vip-booking-v1"
	ApproveSignal   = "manager-approved"
)

type BundleInput struct {
	BundleID   string
	RequireMgr bool
}

// BookVIPBundleWorkflow orchestrates reservations with saga compensations and optional approval.
func BookVIPBundleWorkflow(ctx workflow.Context, in BundleInput) error {
	ao := workflow.ActivityOptions{
		StartToCloseTimeout: 30 * time.Second,
		RetryPolicy: &temporal.RetryPolicy{
			InitialInterval:    time.Second,
			BackoffCoefficient: 2.0,
			MaximumInterval:    30 * time.Second,
			MaximumAttempts:    5,
			NonRetryableErrorTypes: []string{"ErrInvalidBundle"},
		},
	}
	ctx = workflow.WithActivityOptions(ctx, ao)

	if in.RequireMgr {
		approved := false
		ch := workflow.GetSignalChannel(ctx, ApproveSignal)
		sel := workflow.NewSelector(ctx)
		sel.AddReceive(ch, func(c workflow.ReceiveChannel, _ bool) {
			c.Receive(ctx, &approved)
		})
		sel.AddFuture(workflow.NewTimer(ctx, 24*time.Hour), func(workflow.Future) {})
		sel.Select(ctx)
		if !approved {
			return temporal.NewApplicationError("approval timed out or rejected", "ErrApprovalFailed")
		}
	}

	var acts *Activities
	var bookingID string
	if err := workflow.ExecuteActivity(ctx, acts.ReserveTickets, in.BundleID).Get(ctx, &bookingID); err != nil {
		return err
	}

	if err := workflow.ExecuteActivity(ctx, acts.BookTaxi, in.BundleID).Get(ctx, nil); err != nil {
		// Compensate: refund tickets using a disconnected context so cancellation still refunds.
		compCtx, _ := workflow.NewDisconnectedContext(ctx)
		compCtx = workflow.WithActivityOptions(compCtx, ao)
		if compErr := workflow.ExecuteActivity(compCtx, acts.RefundTickets, bookingID).Get(compCtx, nil); compErr != nil {
			return errors.Join(err, compErr)
		}
		return err
	}
	return nil
}

type Activities struct {
	// Inject HTTP/DB clients here.
}

func (a *Activities) ReserveTickets(ctx context.Context, bundleID string) (string, error) {
	if bundleID == "" {
		return "", temporal.NewNonRetryableApplicationError("empty bundle id", "ErrInvalidBundle", nil)
	}
	activity.RecordHeartbeat(ctx, "reserved")
	return "tkt-" + bundleID, nil
}

func (a *Activities) BookTaxi(ctx context.Context, bundleID string) error {
	activity.RecordHeartbeat(ctx, "booking-taxi")
	return nil
}

func (a *Activities) RefundTickets(ctx context.Context, bookingID string) error {
	activity.RecordHeartbeat(ctx, "refunded-"+bookingID)
	return nil
}
```

> [!WARNING]
> Always run saga compensations with `workflow.NewDisconnectedContext(ctx)`. If the parent workflow receives a cancellation while waiting on `BookTaxi`, a regular `ctx` would immediately cancel `RefundTickets` too and leave the booking half-committed.

## Wiring the Temporal Worker and Client

```go
package main

import (
	"context"
	"log"

	"go.temporal.io/sdk/client"
	"go.temporal.io/sdk/worker"
)

func startWorker(ctx context.Context, acts any, wf any) error {
	c, err := client.Dial(client.Options{HostPort: client.DefaultHostPort})
	if err != nil {
		return err
	}
	defer c.Close()

	w := worker.New(c, "vip-booking-v1", worker.Options{
		MaxConcurrentActivityExecutionSize: 32,
	})
	w.RegisterWorkflow(wf)
	w.RegisterActivity(acts)

	if err := w.Start(); err != nil {
		return err
	}
	<-ctx.Done()
	w.Stop()
	return nil
}

var _ = log.Fatal
```

## Determinism Rules & Safe Code Evolution

Inside a Temporal Workflow function:
- Never call `time.Now()`, `time.Sleep()`, `math/rand`, or `os.Getenv()`—use `workflow.Now(ctx)`, `workflow.Sleep(ctx, d)`, and `workflow.SideEffect(ctx, ...)`.
- Never iterate over a Go `map` in a loop that emits activities or timers (Go randomizes map iteration order). Sort keys first.
- When changing workflow logic while old executions are still in flight, gate the new branch with `workflow.GetVersion(ctx, "add-taxi-step", workflow.DefaultVersion, 1)` so replaying old histories takes the old path.

## Deterministic Workflow Unit Testing (`testsuite`)

Temporal's `testsuite.WorkflowTestEnvironment` replays your workflow in memory and fast-forwards timers (even 24-hour timers) in milliseconds:

```go
package vipbooking

import (
	"errors"
	"testing"

	"github.com/stretchr/testify/mock"
	"go.temporal.io/sdk/testsuite"
)

func TestBookVIPBundleWorkflow_CompensatesOnTaxiFailure(t *testing.T) {
	var s testsuite.WorkflowTestSuite
	env := s.NewTestWorkflowEnvironment()

	var acts *Activities
	env.OnActivity(acts.ReserveTickets, mock.Anything, "b-42").Return("tkt-b-42", nil).Once()
	env.OnActivity(acts.BookTaxi, mock.Anything, "b-42").Return(errors.New("no drivers")).Once()
	env.OnActivity(acts.RefundTickets, mock.Anything, "tkt-b-42").Return(nil).Once()

	env.ExecuteWorkflow(BookVIPBundleWorkflow, BundleInput{BundleID: "b-42"})
	if !env.IsWorkflowCompleted() {
		t.Fatal("expected workflow to complete")
	}
	if err := env.GetWorkflowError(); err == nil {
		t.Fatal("expected workflow error when taxi fails")
	}
	env.AssertExpectations(t)
}
```

## Production Checklist

- [ ] Non-retryable validation/business errors use `temporal.NewNonRetryableApplicationError`.
- [ ] Long activities call `activity.RecordHeartbeat` and set `HeartbeatTimeout`.
- [ ] Compensations execute under `workflow.NewDisconnectedContext(ctx)`.
- [ ] Workflow code changes use `workflow.GetVersion` before deploying alongside running executions.
- [ ] Unit tests cover happy path, compensation rollback, and signal timeout via `testsuite`.
