---
title: '06. Zero-Downtime Schema Migrations (Expand-and-Contract)'
---

# 06. Zero-Downtime Schema Migrations (Expand-and-Contract)

In a rolling deployment, **Version N and Version N+1 of your Go service run simultaneously** against the same PostgreSQL database. If a migration renames a column, drops a column, or runs a naive `CREATE INDEX` without `CONCURRENTLY`, either the old pods crash immediately or PostgreSQL's lock queue stalls every live request in production.

![Four-phase zero-downtime Expand-and-Contract PostgreSQL schema migration lifecycle: Expand with nullable column and lock_timeout, Dual-Write and throttled backfill, Verify and cutover reads, and Contract old column](../../images/diagram-go-expand-contract-migration.svg)

## The PostgreSQL lock-queue trap

Even a "fast" metadata change like `ALTER TABLE orders ADD COLUMN total_minor BIGINT` needs an `ACCESS EXCLUSIVE` lock for a millisecond. If an analytics report is currently holding an `ACCESS SHARE` lock on `orders` for 30 seconds:
1. `ALTER TABLE` requests `ACCESS EXCLUSIVE` and **waits** in the lock queue behind the report.
2. **Every new `SELECT` and `INSERT` from production Go pods queues behind the waiting `ALTER TABLE`!**
3. Within 5 seconds, your entire connection pool exhausts and the site goes down.

### Four mandatory PostgreSQL safety rules

1. **Always set `lock_timeout` + retry**: Run `SET LOCAL lock_timeout = '2s'` before any DDL. If it cannot acquire the lock within 2 seconds, abort cleanly so queued traffic drains, sleep with jitter, and retry.
2. **Use [`CREATE INDEX CONCURRENTLY`](https://www.postgresql.org/docs/current/sql-createindex.html)**: Builds the index in two scans without blocking writes (must run outside a transaction block!).
3. **Never add `NOT NULL` or `CHECK` constraints directly on large tables**: First run `ALTER TABLE ... ADD CONSTRAINT chk_pos CHECK (total_minor > 0) NOT VALID` (instant metadata lock), then run `ALTER TABLE ... VALIDATE CONSTRAINT chk_pos` (acquires only `SHARE UPDATE EXCLUSIVE`, allowing reads and writes concurrently).
4. **Follow the 4-phase Expand-and-Contract sequence**:
   - **Expand**: Add the new nullable column + concurrent index. Deploy.
   - **Dual-Write & Backfill**: Go writes both old and new columns; a throttled keyset-batched worker backfills historical rows.
   - **Verify & Cutover**: Verify zero drift/NULLs, validate constraint, switch Go reads to the new column. Deploy.
   - **Contract**: Stop writing the old column (deploy), then `DROP COLUMN` in a final migration.

## Complete runnable Go example: Lock-timeout DDL runner & throttled keyset backfill

Save as `main.go` and run `go run .` to see both (1) a `lock_timeout`-aware DDL retry loop that backs off on transient lock contention (`SQLSTATE 55P03`), and (2) a resumable keyset-paginated backfill worker that throttles between batches to protect primary IOPS and replication lag:

```go
package main

import (
	"context"
	"errors"
	"fmt"
	"time"
)

var ErrLockTimeout = errors.New("SQLSTATE 55P03: canceling statement due to lock timeout")

// ExecDDLWithRetry executes a DDL statement with lock_timeout retry semantics.
func ExecDDLWithRetry(ctx context.Context, maxAttempts int, exec func(context.Context) error) error {
	for attempt := 1; attempt <= maxAttempts; attempt++ {
		err := exec(ctx)
		if err == nil {
			return nil
		}
		if !errors.Is(err, ErrLockTimeout) || attempt == maxAttempts {
			return err
		}
		backoff := time.Duration(attempt) * 150 * time.Millisecond
		fmt.Printf("  attempt %d hit lock_timeout; backing off %v so traffic drains...\n", attempt, backoff)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(backoff):
		}
	}
	return nil
}

// BackfillKeyset migrates historical rows in bounded keyset batches (id > cursor)
// instead of OFFSET, sleeping between batches to keep replication lag flat.
func BackfillKeyset(ctx context.Context, batchSize int, sleepBetween time.Duration, step func(afterID int64, limit int) (lastID int64, updated int, err error)) (int, error) {
	var cursor int64
	total := 0
	for {
		if err := ctx.Err(); err != nil {
			return total, err
		}
		lastID, updated, err := step(cursor, batchSize)
		if err != nil {
			return total, err
		}
		if updated == 0 {
			return total, nil
		}
		total += updated
		cursor = lastID
		fmt.Printf("  backfilled batch: updated=%d cursor_id=%d total=%d\n", updated, cursor, total)
		time.Sleep(sleepBetween)
	}
}

func main() {
	ctx := context.Background()

	// 1. Simulate DDL hitting a transient 55P03 lock_timeout twice before succeeding.
	calls := 0
	err := ExecDDLWithRetry(ctx, 5, func(ctx context.Context) error {
		calls++
		if calls < 3 {
			return ErrLockTimeout
		}
		fmt.Println("  DDL succeeded: ALTER TABLE orders ADD COLUMN total_minor BIGINT")
		return nil
	})
	if err != nil {
		panic(err)
	}

	// 2. Simulate throttled keyset backfill over 250 historical rows in batches of 100.
	const totalRows = int64(250)
	migrated, err := BackfillKeyset(ctx, 100, 10*time.Millisecond, func(afterID int64, limit int) (int64, int, error) {
		if afterID >= totalRows {
			return afterID, 0, nil
		}
		end := min(afterID+int64(limit), totalRows)
		return end, int(end - afterID), nil
	})
	if err != nil {
		panic(err)
	}
	fmt.Printf("Backfill complete: %d rows migrated with zero table locks\n", migrated)
}
```

**Expected output:**

```text
  attempt 1 hit lock_timeout; backing off 150ms so traffic drains...
  attempt 2 hit lock_timeout; backing off 300ms so traffic drains...
  DDL succeeded: ALTER TABLE orders ADD COLUMN total_minor BIGINT
  backfilled batch: updated=100 cursor_id=100 total=100
  backfilled batch: updated=100 cursor_id=200 total=200
  backfilled batch: updated=50 cursor_id=250 total=250
Backfill complete: 250 rows migrated with zero table locks
```

## Reference materials

- [PostgreSQL `CREATE INDEX CONCURRENTLY` Documentation](https://www.postgresql.org/docs/current/sql-createindex.html)
- [PostgreSQL Explicit Locking Modes](https://www.postgresql.org/docs/current/explicit-locking.html)
- [Migrations and SQL job queues](02-migrations-and-sql-queues.md)
