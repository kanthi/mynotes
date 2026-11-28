---
title: '03. Clean Architecture & Pragmatic DDD in Go'
---

# Clean Architecture & Pragmatic DDD in Go

Go's implicit interfaces make Hexagonal (Ports & Adapters) architecture natural—as long as you avoid Java-style over-abstraction and keep interfaces **small and defined at the consumer**.

## Pragmatic Package Layout

Organize by **bounded context / feature** rather than horizontal technical buckets (`models/`, `controllers/`, `services/`):

```text
cmd/api/main.go             # Composition root: wires config, DB, HTTP, broker
internal/
  billing/                  # Feature / bounded-context package
    domain.go               # Entities, value objects, invariants (zero infra imports)
    service.go              # Use cases + small consumer-defined Repository/Transactor ports
    postgres_repo.go        # PostgreSQL adapter implementing Repository
    http_handler.go         # HTTP transport adapter
```

## Key Principles in Go

1. **Define interfaces where they are used, not where they are implemented:** `billing.Service` declares `type InvoiceStore interface { Save(context.Context, Invoice) error }`. `postgres_repo.go` satisfies it implicitly.
2. **Protect invariants in constructors and methods:** Expose `NewMoney(amount int64, currency string) (Money, error)` instead of letting callers mutate raw structs into invalid states.
3. **Avoid premature ceremony:** A simple CRUD endpoint does not need 5 layers of DTOs. Introduce domain aggregates and event buses when business invariants or cross-service workflows genuinely demand them.

| Anti-Pattern | Pragmatic Go Alternative |
|--------------|--------------------------|
| Mirroring every struct with a `IUserRepository` interface in `repo/` | Define a 2-method interface inside the calling service package |
| Anemic structs with public setters and validation scattered in handlers | Validated value objects (`NewMoney`) and state-transition methods (`Invoice.MarkPaid`) |
| Leaking `*pgx.Tx` or `sql.NullString` into `domain.go` | Inject a `Transactor` port (`WithinTx(ctx, fn)`) |

## Dependency Inversion Diagram & Consumer-Defined Port Lab

![Go Clean Architecture and Hexagonal Ports and Adapters dependency inversion](../../images/diagram-go-clean-architecture-ports.svg)

In idiomatic Go, enforce domain invariants inside value objects and aggregates, and accept small consumer-defined ports (including a `Transactor` when multiple repositories must commit atomically):

```go
package billing

import (
	"context"
	"errors"
	"fmt"
	"strings"
)

var (
	ErrInvalidAmount    = errors.New("amount must be positive")
	ErrInvalidCurrency  = errors.New("currency must be a 3-letter ISO code")
	ErrAlreadyPaid      = errors.New("invoice already paid")
	ErrCurrencyMismatch = errors.New("currency mismatch")
)

// Money is an immutable Value Object protecting currency and non-negative invariants.
type Money struct {
	amountCents int64
	currency    string
}

func NewMoney(amountCents int64, currency string) (Money, error) {
	if amountCents <= 0 {
		return Money{}, ErrInvalidAmount
	}
	ccy := strings.ToUpper(strings.TrimSpace(currency))
	if len(ccy) != 3 {
		return Money{}, ErrInvalidCurrency
	}
	return Money{amountCents: amountCents, currency: ccy}, nil
}

func (m Money) AmountCents() int64 { return m.amountCents }
func (m Money) Currency() string   { return m.currency }

type InvoiceStatus string

const (
	StatusOpen InvoiceStatus = "open"
	StatusPaid InvoiceStatus = "paid"
)

type Invoice struct {
	ID     string
	Total  Money
	Status InvoiceStatus
}

func (inv *Invoice) MarkPaid(paid Money) error {
	if inv.Status == StatusPaid {
		return ErrAlreadyPaid
	}
	if paid.Currency() != inv.Total.Currency() {
		return ErrCurrencyMismatch
	}
	if paid.AmountCents() < inv.Total.AmountCents() {
		return fmt.Errorf("underpayment: got %d, need %d", paid.AmountCents(), inv.Total.AmountCents())
	}
	inv.Status = StatusPaid
	return nil
}

// Ports defined by the consumer (billing), not the database package.
type InvoiceStore interface {
	Get(ctx context.Context, id string) (Invoice, error)
	Save(ctx context.Context, inv Invoice) error
}

type Transactor interface {
	WithinTx(ctx context.Context, fn func(ctx context.Context) error) error
}

type Service struct {
	store InvoiceStore
	tx    Transactor
}

func NewService(store InvoiceStore, tx Transactor) *Service {
	return &Service{store: store, tx: tx}
}

func (s *Service) Issue(ctx context.Context, inv Invoice) error {
	if inv.ID == "" {
		return errors.New("invoice id required")
	}
	if inv.Total.AmountCents() <= 0 {
		return ErrInvalidAmount
	}
	return s.store.Save(ctx, inv)
}

func (s *Service) Pay(ctx context.Context, id string, paid Money) error {
	return s.tx.WithinTx(ctx, func(ctx context.Context) error {
		inv, err := s.store.Get(ctx, id)
		if err != nil {
			return err
		}
		if err := inv.MarkPaid(paid); err != nil {
			return err
		}
		return s.store.Save(ctx, inv)
	})
}
```

## Unit Tests & Benchmarks Without Any Database

Because `Service` depends only on `InvoiceStore` and `Transactor`, domain rules and use-case transactions run in microseconds with a tiny in-memory fake:

```go
package billing

import (
	"context"
	"errors"
	"sync"
	"testing"
)

type memStore struct {
	mu   sync.Mutex
	data map[string]Invoice
}

func (m *memStore) Get(_ context.Context, id string) (Invoice, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	inv, ok := m.data[id]
	if !ok {
		return Invoice{}, errors.New("not found")
	}
	return inv, nil
}

func (m *memStore) Save(_ context.Context, inv Invoice) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.data[inv.ID] = inv
	return nil
}

type noopTx struct{}

func (noopTx) WithinTx(ctx context.Context, fn func(context.Context) error) error {
	return fn(ctx)
}

func TestService_IssueAndPay(t *testing.T) {
	store := &memStore{data: map[string]Invoice{}}
	svc := NewService(store, noopTx{})

	usd50, err := NewMoney(5000, "usd")
	if err != nil {
		t.Fatalf("NewMoney: %v", err)
	}
	if err := svc.Issue(t.Context(), Invoice{ID: "inv-1", Total: usd50, Status: StatusOpen}); err != nil {
		t.Fatalf("Issue: %v", err)
	}
	if err := svc.Pay(t.Context(), "inv-1", usd50); err != nil {
		t.Fatalf("Pay: %v", err)
	}
	if err := svc.Pay(t.Context(), "inv-1", usd50); !errors.Is(err, ErrAlreadyPaid) {
		t.Fatalf("expected ErrAlreadyPaid on duplicate pay, got %v", err)
	}
}

func BenchmarkService_Pay(b *testing.B) {
	store := &memStore{data: map[string]Invoice{}}
	svc := NewService(store, noopTx{})
	usd50, _ := NewMoney(5000, "USD")

	b.ReportAllocs()
	for b.Loop() {
		_ = store.Save(b.Context(), Invoice{ID: "inv-b", Total: usd50, Status: StatusOpen})
		if err := svc.Pay(b.Context(), "inv-b", usd50); err != nil {
			b.Fatal(err)
		}
	}
}
```

## Production Checklist

- [ ] Domain packages import zero database, HTTP, or framework packages.
- [ ] Interfaces are declared by consumers and contain only the methods that caller needs.
- [ ] Value objects (`Money`, `Email`, `DateRange`) enforce invariants at construction time.
- [ ] Domain unit tests run without Docker or external databases.

## Related Chapters

- [29. EventDrivenDev](../29-event-driven-dev/index.md)
- [82. SOLID Design in Go](../21-security/82-solid-design.md)
