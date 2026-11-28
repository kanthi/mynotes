---
title: '02. Migrations, SQL Job Queues & SQLite WAL'
---

# Migrations, SQL Job Queues & SQLite WAL

Many Go services do not need a separate Redis or RabbitMQ cluster for background jobs—PostgreSQL's `SELECT ... FOR UPDATE SKIP LOCKED` provides a transactional, ACID-consistent job queue, and embedded SQLite in WAL mode handles single-node tools with zero external ops.

## Schema Migrations (`goose` + `//go:embed`)

Embed SQL migration files directly into your Go binary so deployments are self-contained and never drift from the application code. Always write **expand-and-contract** migrations so rolling Kubernetes deployments never fail against the old schema:

| Phase | Database Change | Application Code |
|-------|-----------------|------------------|
| 1. Expand | Add new nullable column / new table | Old code ignores it |
| 2. Dual-write | Keep old + new columns | New code writes both, reads old (fallback new) |
| 3. Backfill + Enforce | Backfill NULLs, add `NOT NULL` | New code reads/writes new column |
| 4. Contract | Drop old column in next release | Old code is fully retired |

```go
package migrate

import (
	"context"
	"database/sql"
	"embed"
	"fmt"

	"github.com/pressly/goose/v3"
)

//go:embed migrations/*.sql
var embedMigrations embed.FS

// Apply runs all pending embedded SQL migrations inside a bounded context.
func Apply(ctx context.Context, db *sql.DB) error {
	goose.SetBaseFS(embedMigrations)
	if err := goose.SetDialect("postgres"); err != nil {
		return fmt.Errorf("set goose dialect: %w", err)
	}
	if err := goose.UpContext(ctx, db, "migrations"); err != nil {
		return fmt.Errorf("run goose up: %w", err)
	}
	return nil
}
```

## Transactional Job Queue with `SKIP LOCKED`

PostgreSQL `FOR UPDATE SKIP LOCKED` lets multiple Go worker replicas claim jobs concurrently without blocking each other or running the same job twice:

```sql
-- migrations/001_jobs.sql
CREATE TABLE IF NOT EXISTS jobs (
    id           BIGSERIAL PRIMARY KEY,
    kind         TEXT NOT NULL,
    payload      JSONB NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending', -- pending | running | done | dead
    attempts     INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 5,
    run_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at   TIMESTAMPTZ,
    last_error   TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_ready
    ON jobs (run_at ASC)
    WHERE status = 'pending';
```

Pair the SQL claim query with a clean Go worker loop that commits claim, executes work outside the claim lock, and records completion, exponential backoff retry, or dead-letter transition:

```go
package queue

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

type Job struct {
	ID          int64
	Kind        string
	Payload     []byte
	Attempts    int32
	MaxAttempts int32
}

const claimSQL = `
WITH next_job AS (
    SELECT id
    FROM jobs
    WHERE status = 'pending' AND run_at <= NOW()
    ORDER BY run_at ASC
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
UPDATE jobs
SET status = 'running', started_at = NOW(), attempts = attempts + 1
FROM next_job
WHERE jobs.id = next_job.id
RETURNING jobs.id, jobs.kind, jobs.payload, jobs.attempts, jobs.max_attempts;
`

func ClaimNext(ctx context.Context, pool *pgxpool.Pool) (*Job, error) {
	var j Job
	err := pool.QueryRow(ctx, claimSQL).Scan(&j.ID, &j.Kind, &j.Payload, &j.Attempts, &j.MaxAttempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("claim job: %w", err)
	}
	return &j, nil
}

func FinishJob(ctx context.Context, pool *pgxpool.Pool, j *Job, execErr error) error {
	if execErr == nil {
		_, err := pool.Exec(ctx, `UPDATE jobs SET status = 'done', last_error = NULL WHERE id = $1`, j.ID)
		return err
	}
	if j.Attempts >= j.MaxAttempts {
		_, err := pool.Exec(ctx,
			`UPDATE jobs SET status = 'dead', last_error = $2 WHERE id = $1`,
			j.ID, execErr.Error(),
		)
		return err
	}
	backoff := time.Duration(1<<min(j.Attempts, 6)) * time.Second
	_, err := pool.Exec(ctx,
		`UPDATE jobs SET status = 'pending', run_at = NOW() + $2::interval, last_error = $3 WHERE id = $1`,
		j.ID, backoff.String(), execErr.Error(),
	)
	return err
}
```

> [!IMPORTANT]
> Add a **reaper query** on a 1-minute ticker that resets jobs stuck in `status = 'running'` with `started_at < NOW() - INTERVAL '5 minutes'` back to `'pending'` (or `'dead'`) in case a worker pod is OOM-killed mid-job.

## Embedded SQLite in WAL Mode

For CLI tools, edge agents, and single-node services, use `modernc.org/sqlite` (pure Go, `CGO_ENABLED=0`) with WAL mode enabled. Split your handles into a **single-connection writer** (`SetMaxOpenConns(1)`) and a **multi-connection reader pool** so writes serialize cleanly in Go rather than colliding with `SQLITE_BUSY`:

```go
package sqlitewal

import (
	"context"
	"database/sql"
	"fmt"

	_ "modernc.org/sqlite"
)

type Store struct {
	Writer *sql.DB
	Reader *sql.DB
}

func Open(ctx context.Context, path string) (*Store, error) {
	dsn := fmt.Sprintf("file:%s?_pragma=journal_mode(WAL)&_pragma=synchronous(NORMAL)&_pragma=busy_timeout(5000)&_pragma=foreign_keys(ON)", path)

	writer, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open writer: %w", err)
	}
	writer.SetMaxOpenConns(1) // Serialize writers in Go to prevent SQLITE_BUSY.

	reader, err := sql.Open("sqlite", dsn)
	if err != nil {
		_ = writer.Close()
		return nil, fmt.Errorf("open reader: %w", err)
	}
	reader.SetMaxOpenConns(4)

	if err := writer.PingContext(ctx); err != nil {
		_ = writer.Close()
		_ = reader.Close()
		return nil, fmt.Errorf("ping sqlite: %w", err)
	}
	return &Store{Writer: writer, Reader: reader}, nil
}

func (s *Store) Close() error {
	return errorsJoin(s.Reader.Close(), s.Writer.Close())
}

func errorsJoin(errs ...error) error {
	for _, err := range errs {
		if err != nil {
			return err
		}
	}
	return nil
}
```

## Testing Concurrent SQLite WAL Readers and Writers

```go
package sqlitewal

import (
	"path/filepath"
	"sync"
	"testing"
)

func TestConcurrentWALReadWrite(t *testing.T) {
	ctx := t.Context()
	store, err := Open(ctx, filepath.Join(t.TempDir(), "state.db"))
	if err != nil {
		t.Fatalf("open wal store: %v", err)
	}
	defer store.Close()

	if _, err := store.Writer.ExecContext(ctx, `CREATE TABLE events (id INTEGER PRIMARY KEY, body TEXT)`); err != nil {
		t.Fatalf("create table: %v", err)
	}

	var wg sync.WaitGroup
	for w := range 4 {
		wg.Go(func() {
			for i := range 25 {
				if _, err := store.Writer.ExecContext(ctx, `INSERT INTO events (body) VALUES (?)`, w*100+i); err != nil {
					t.Errorf("write failed: %v", err)
				}
			}
		})
	}
	for range 4 {
		wg.Go(func() {
			for range 25 {
				var count int
				if err := store.Reader.QueryRowContext(ctx, `SELECT COUNT(*) FROM events`).Scan(&count); err != nil {
					t.Errorf("read failed: %v", err)
				}
			}
		})
	}
	wg.Wait()
}
```

## Production Checklist

- [ ] Migrations are embedded via `//go:embed` and follow expand-and-contract ordering.
- [ ] `SKIP LOCKED` queues include a partial index on `(run_at)` where `status = 'pending'`.
- [ ] Stuck-job reaper resets crashed `'running'` rows after a visibility timeout.
- [ ] SQLite WAL sets `MaxOpenConns(1)` on the writer handle and enables `foreign_keys(ON)` + `busy_timeout(5000)`.
