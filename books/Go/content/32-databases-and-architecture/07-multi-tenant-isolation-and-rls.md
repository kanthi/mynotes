---
title: '07. Multi-Tenant Isolation & PostgreSQL Row-Level Security (RLS)'
---

# 07. Multi-Tenant Isolation & PostgreSQL Row-Level Security (RLS)

In a multi-tenant B2B Go backend, relying solely on every developer remembering `WHERE tenant_id = $1` on every SQL query is a ticking time bomb. One forgotten predicate in a new admin report or background job leaks Customer A's private records to Customer B. **PostgreSQL [Row-Level Security (RLS)](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)** turns tenant isolation into a storage-engine invariant enforced automatically on every `SELECT`, `INSERT`, `UPDATE`, and `DELETE`.

![Multi-tenant Go application and PostgreSQL Row-Level Security pooling diagram showing request tenant extraction, transaction-scoped SET LOCAL app.tenant_id preventing pgxpool session leaks, and FORCE ROW LEVEL SECURITY](../../images/diagram-go-multitenant-rls-pool.svg)

## Pool vs. Bridge vs. Silo and RLS rules

- **Pool (Shared DB + RLS)**: One schema, one migration pipeline, instant tenant signup. Requires `FORCE ROW LEVEL SECURITY` and tenant-leading B-tree indexes `(tenant_id, id)`.
- **Bridge (Schema per tenant)**: Separate schemas in one DB; migrations slow down past ~500 tenants.
- **Silo (Dedicated DB per tenant)**: Strictest isolation for regulated enterprise tiers; highest infrastructure cost.

### Three critical PostgreSQL RLS gotchas

1. **`ENABLE` vs. `FORCE ROW LEVEL SECURITY`**: `ENABLE` does **not** apply to the table owner! Always run `ALTER TABLE ... FORCE ROW LEVEL SECURITY` **and** connect your Go service as a non-superuser role without `BYPASSRLS`.
2. **Never use session-level `SET` with `pgxpool` / `database/sql`**: A connection pool reuses physical connections across different tenants. Always bind the tenant inside a transaction using `SELECT set_config('app.tenant_id', $1, true)` (`is_local = true` = `SET LOCAL`), which PostgreSQL clears automatically on `COMMIT` or `ROLLBACK`.
3. **Always index `(tenant_id, ...)` first**: Without a tenant-leading index, PostgreSQL may scan across other tenants' rows before applying the RLS filter, turning one large tenant into a noisy neighbor. Pair RLS with `SET LOCAL statement_timeout = '5s'` and per-tenant rate limits.

```sql
CREATE ROLE app_runtime NOINHERIT LOGIN PASSWORD 'change-me';

CREATE TABLE invoices (
    id           UUID PRIMARY KEY,
    tenant_id    UUID NOT NULL,
    amount_minor BIGINT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_invoices_tenant_created ON invoices (tenant_id, created_at DESC);

ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE invoices FORCE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON invoices
    FOR ALL TO app_runtime
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);
```

## Complete runnable Go example: Pooled RLS transaction guard & per-tenant rate limiter

Save as `main.go` and run `go run .` to see how a transaction-scoped `WithTenantTx` prevents cross-tenant leakage even when two tenants share a single pooled connection (`maxConns = 1`), combined with a per-tenant token bucket:

```go
package main

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"
)

type ctxKey string

const tenantCtxKey ctxKey = "tenant_id"

func WithTenant(ctx context.Context, tenantID string) context.Context {
	return context.WithValue(ctx, tenantCtxKey, tenantID)
}

func TenantFrom(ctx context.Context) (string, bool) {
	id, ok := ctx.Value(tenantCtxKey).(string)
	return id, ok && id != ""
}

// SimulatedPooledConn models a single reused database connection with RLS policy enforcement.
type SimulatedPooledConn struct {
	mu            sync.Mutex
	localTenantID string // Cleared automatically on Commit/Rollback (SET LOCAL semantics)
	rows          []struct{ TenantID, Data string }
}

func (c *SimulatedPooledConn) WithTenantTx(ctx context.Context, fn func(queryAll func() []string) error) error {
	tid, ok := TenantFrom(ctx)
	if !ok {
		return errors.New("missing tenant_id in context: refusing unscoped DB access")
	}
	c.mu.Lock()
	defer func() {
		c.localTenantID = "" // SET LOCAL auto-reset on transaction end!
		c.mu.Unlock()
	}()
	c.localTenantID = tid

	// Even a query with NO WHERE clause only sees rows matching localTenantID (RLS).
	queryAll := func() []string {
		var out []string
		for _, r := range c.rows {
			if r.TenantID == c.localTenantID {
				out = append(out, r.Data)
			}
		}
		return out
	}
	return fn(queryAll)
}

// TenantLimiter enforces per-tenant burst limits so one noisy tenant cannot starve peers.
type TenantLimiter struct {
	mu      sync.Mutex
	buckets map[string]*bucket
	cap     float64
	rate    float64 // tokens per second
}

type bucket struct {
	tokens float64
	last   time.Time
}

func NewTenantLimiter(capacity, refillPerSec float64) *TenantLimiter {
	return &TenantLimiter{buckets: make(map[string]*bucket), cap: capacity, rate: refillPerSec}
}

func (l *TenantLimiter) Allow(tenantID string, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	b, ok := l.buckets[tenantID]
	if !ok {
		b = &bucket{tokens: l.cap, last: now}
		l.buckets[tenantID] = b
	}
	elapsed := now.Sub(b.last).Seconds()
	b.tokens = min(l.cap, b.tokens+elapsed*l.rate)
	b.last = now
	if b.tokens < 1 {
		return false
	}
	b.tokens--
	return true
}

func main() {
	conn := &SimulatedPooledConn{
		rows: []struct{ TenantID, Data string }{
			{"tenant-acme", "ACME Invoice #101 ($500)"},
			{"tenant-globex", "Globex Invoice #202 ($900)"},
		},
	}

	// 1. Interleave Tenant A and Tenant B on the EXACT SAME pooled connection.
	for _, tid := range []string{"tenant-acme", "tenant-globex"} {
		ctx := WithTenant(context.Background(), tid)
		_ = conn.WithTenantTx(ctx, func(queryAll func() []string) error {
			fmt.Printf("RLS SELECT * as %-14s -> %v\n", tid, queryAll())
			return nil
		})
	}

	// 2. Unscoped context fails closed immediately.
	err := conn.WithTenantTx(context.Background(), func(func() []string) error { return nil })
	fmt.Println("Unscoped request result:", err)

	// 3. Per-tenant rate limiter isolates noisy Tenant A without throttling Tenant B.
	lim := NewTenantLimiter(2, 1)
	now := time.Now()
	fmt.Printf("ACME burst (cap=2): req1=%v req2=%v req3=%v | Globex req1=%v\n",
		lim.Allow("tenant-acme", now),
		lim.Allow("tenant-acme", now),
		lim.Allow("tenant-acme", now),
		lim.Allow("tenant-globex", now),
	)
}
```

**Expected output:**

```text
RLS SELECT * as tenant-acme    -> [ACME Invoice #101 ($500)]
RLS SELECT * as tenant-globex  -> [Globex Invoice #202 ($900)]
Unscoped request result: missing tenant_id in context: refusing unscoped DB access
ACME burst (cap=2): req1=true req2=true req3=false | Globex req1=true
```

## Reference materials

- [PostgreSQL Row Security Policies (`ddl-rowsecurity`)](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- [PostgreSQL with `pgx/v5` and `sqlc`](01-pgx-and-sqlc.md)
- [Multi-Tenant SaaS & Metered Billing Control Plane Capstone](../99-projects/101-system-design/21-multi-tenant-saas-control-plane.md)
- [Enterprise Workplace Social Network Capstone](../99-projects/101-system-design/19-enterprise-workplace-social.md)
