---
title: '01. PostgreSQL with pgx/v5 and sqlc'
---

# PostgreSQL with `pgx/v5` and `sqlc`

While `database/sql` is great for portable drivers, **`pgx/v5`** unlocks native PostgreSQL features (binary wire protocol, `COPY`, `pgx.Batch`, `pgxpool`, `LISTEN/NOTIFY`, and structured `pgconn.PgError` codes). Pairing `pgx/v5` with **`sqlc`** gives you compile-time-checked SQL queries with zero ORM magic.

## Configuring `pgxpool` for Production

Always bound pool sizes, connection lifetimes, and acquire timeouts. Divide your PostgreSQL `max_connections` budget across all running application pods and background workers so deployments do not exhaust database slots.

```go
package db

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// OpenPool initializes a production-ready pgxpool with bounded lifetimes and health checks.
func OpenPool(ctx context.Context, dsn string) (*pgxpool.Pool, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("parse dsn: %w", err)
	}
	cfg.MaxConns = 25
	cfg.MinConns = 5
	cfg.MaxConnLifetime = 30 * time.Minute
	cfg.MaxConnIdleTime = 5 * time.Minute
	cfg.HealthCheckPeriod = 1 * time.Minute
	cfg.ConnConfig.ConnectTimeout = 5 * time.Second

	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, fmt.Errorf("create pool: %w", err)
	}
	pingCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	if err := pool.Ping(pingCtx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("ping db: %w", err)
	}
	return pool, nil
}
```

> [!TIP]
> Export `pool.Stat()` (`AcquiredConns()`, `IdleConns()`, `MaxConns()`, `EmptyAcquireCount()`) as Prometheus gauges/counters so connection-pool saturation shows up before requests time out.

## Generate repeatable backend practice projects

A small kata generator can turn a schema specification into a focused backend exercise: choose a bounded set of related tables, write Goose migrations, describe queries, run `sqlc`, and implement a few HTTP operations. Keep the generated specification as the contract for the exercise; generation should not silently write application code that the learner is meant to design.

Represent table dependencies explicitly and generate them in topological order so referenced tables exist before foreign keys are created. Give the generator a seed (or accept a fixed schema file) so a failing exercise can be reproduced. Include constraints such as unique keys and foreign keys in the migration, then test their behavior through the repository and API rather than checking only that `sqlc generate` succeeds.

An effective kata checks the complete loop:

1. Apply migrations to an empty PostgreSQL database and verify rollback or rebuild behavior.
2. Generate typed query code and fail CI if regeneration changes checked-in files.
3. Test successful reads and writes, missing records, uniqueness violations, and invalid references.
4. Exercise the HTTP boundary and confirm that database errors map to stable client responses.

This makes schema generation a way to create varied practice problems, not a substitute for migration review or integration tests. See [database migrations and SQL queues](02-migrations-and-sql-queues.md) for lifecycle and production migration practices.

## Type-Safe Queries with `sqlc`

Configure `sqlc.yaml` to target `pgx/v5` directly so generated code avoids the `database/sql` wrapper layer and exposes `DBTX` interfaces compatible with both `*pgxpool.Pool` and `pgx.Tx`:

```yaml
# sqlc.yaml
version: "2"
sql:
  - engine: "postgresql"
    queries: "queries/"
    schema: "migrations/"
    gen:
      go:
        package: "dbgen"
        out: "internal/dbgen"
        sql_package: "pgx/v5"
        emit_interface: true
        emit_empty_slices: true
        overrides:
          - db_type: "timestamptz"
            go_type: "time.Time"
```

Write plain SQL in `queries/orders.sql`, run `sqlc generate`, and call generated methods:

```sql
-- name: CreateOrder :one
INSERT INTO orders (id, customer_email, total_cents)
VALUES ($1, $2, $3)
RETURNING id, customer_email, total_cents, created_at;

-- name: InsertOrderItem :exec
INSERT INTO order_items (order_id, sku, qty, unit_price_cents)
VALUES ($1, $2, $3, $4);
```

## Transactions and PostgreSQL Error Mapping

Wrap multi-statement writes in `pgx.BeginTxFunc` (or `pool.BeginTx` with `defer tx.Rollback(ctx)`). Map driver-level `pgconn.PgError` SQLSTATE codes (`23505` unique violation, `23503` foreign key violation, `40001` serialization failure) to clear domain errors rather than leaking raw SQL messages to callers.

```go
package orders

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

var (
	ErrDuplicateOrder   = errors.New("order already exists")
	ErrRetryableConflict = errors.New("serialization conflict; retry")
)

// Queries mirrors the sqlc-generated Querier subset needed here.
type Queries interface {
	WithTx(tx pgx.Tx) Queries
	CreateOrder(ctx context.Context, id, email string, totalCents int64) error
	InsertOrderItem(ctx context.Context, orderID, sku string, qty int32, priceCents int64) error
}

type LineItem struct {
	SKU        string
	Qty        int32
	PriceCents int64
}

func CreateOrderWithItems(ctx context.Context, pool *pgxpool.Pool, q Queries, orderID, email string, items []LineItem) error {
	var total int64
	for _, it := range items {
		total += int64(it.Qty) * it.PriceCents
	}

	err := pgx.BeginTxFunc(ctx, pool, pgx.TxOptions{IsoLevel: pgx.ReadCommitted}, func(tx pgx.Tx) error {
		qtx := q.WithTx(tx)
		if err := qtx.CreateOrder(ctx, orderID, email, total); err != nil {
			return err
		}
		for _, it := range items {
			if err := qtx.InsertOrderItem(ctx, orderID, it.SKU, it.Qty, it.PriceCents); err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return mapPgError(err)
	}
	return nil
}

func mapPgError(err error) error {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		switch pgErr.Code {
		case "23505": // unique_violation
			return fmt.Errorf("%w (%s)", ErrDuplicateOrder, pgErr.ConstraintName)
		case "40001", "40P01": // serialization_failure / deadlock_detected
			return fmt.Errorf("%w: %s", ErrRetryableConflict, pgErr.Code)
		}
	}
	return err
}
```

## Pipelining with `pgx.Batch` and Bulk `CopyFrom`

When inserting or updating dozens of rows, `pgx.Batch` pipelines all queries in a single network round-trip instead of N sequential RTTs—often cutting latency by 5–10×. For thousands of rows, `CopyFrom` uses PostgreSQL's binary `COPY FROM STDIN` protocol:

```go
package orders

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// InsertItemsBatch sends all item inserts in one network round-trip.
func InsertItemsBatch(ctx context.Context, pool *pgxpool.Pool, orderID string, items []LineItem) error {
	batch := &pgx.Batch{}
	const stmt = `INSERT INTO order_items (order_id, sku, qty, unit_price_cents) VALUES ($1, $2, $3, $4)`
	for _, it := range items {
		batch.Queue(stmt, orderID, it.SKU, it.Qty, it.PriceCents)
	}

	br := pool.SendBatch(ctx, batch)
	defer br.Close()

	for i := range items {
		if _, err := br.Exec(); err != nil {
			return fmt.Errorf("batch item %d (%s): %w", i, items[i].SKU, err)
		}
	}
	return br.Close()
}

// BulkImportItems streams thousands of rows via PostgreSQL COPY protocol.
func BulkImportItems(ctx context.Context, pool *pgxpool.Pool, orderID string, items []LineItem) (int64, error) {
	rows := make([][]any, len(items))
	for i, it := range items {
		rows[i] = []any{orderID, it.SKU, it.Qty, it.PriceCents}
	}
	return pool.CopyFrom(
		ctx,
		pgx.Identifier{"order_items"},
		[]string{"order_id", "sku", "qty", "unit_price_cents"},
		pgx.CopyFromRows(rows),
	)
}
```

> [!WARNING]
> Always read **every** queued result (`br.Exec()` or `br.QueryRow()`) and explicitly check `br.Close()`. If you return early without closing `BatchResults`, the underlying connection stays dirty until `defer br.Close()` drains it.

## Testing Error Mapping and Benchmarking Batch Construction

Pure error-mapping logic and batch/row-slice construction can be tested and benchmarked with zero database dependency, while integration tests target an ephemeral PostgreSQL instance behind an `integration` build tag:

```go
package orders

import (
	"errors"
	"testing"

	"github.com/jackc/pgx/v5/pgconn"
)

func TestMapPgError(t *testing.T) {
	tests := []struct {
		name string
		err  error
		want error
	}{
		{
			name: "unique violation maps to ErrDuplicateOrder",
			err:  &pgconn.PgError{Code: "23505", ConstraintName: "orders_pkey"},
			want: ErrDuplicateOrder,
		},
		{
			name: "serialization failure maps to ErrRetryableConflict",
			err:  &pgconn.PgError{Code: "40001"},
			want: ErrRetryableConflict,
		},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got := mapPgError(tc.err)
			if !errors.Is(got, tc.want) {
				t.Fatalf("got %v, want errors.Is(..., %v)", got, tc.want)
			}
		})
	}
}

func BenchmarkBuildCopyRows(b *testing.B) {
	items := make([]LineItem, 500)
	for i := range items {
		items[i] = LineItem{SKU: "SKU-001", Qty: 2, PriceCents: 1999}
	}
	b.ReportAllocs()
	for b.Loop() {
		rows := make([][]any, len(items))
		for i, it := range items {
			rows[i] = []any{"ord-1", it.SKU, it.Qty, it.PriceCents}
		}
		if len(rows) != len(items) {
			b.Fatal("unexpected length")
		}
	}
}
```

## Production Checklist

- [ ] `pgxpool.Config` sets explicit `MaxConns`, `MaxConnLifetime`, `MaxConnIdleTime`, and `ConnectTimeout`.
- [ ] `sqlc generate` is verified in CI (`git diff --exit-code internal/dbgen`) so SQL and Go never drift.
- [ ] `pgconn.PgError` SQLSTATE codes (`23505`, `23503`, `40001`) are mapped to typed domain errors.
- [ ] Multi-row inserts use `pgx.Batch` (10–200 rows) or `CopyFrom` (200+ rows).
- [ ] Every `BatchResults` checks all queued results and calls `br.Close()`.
