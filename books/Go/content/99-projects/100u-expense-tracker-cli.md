---
title: '100u Project: Expense Tracker CLI'
---

# 100u Build an Expense Tracker CLI (Interfaces, Errors & Tests)

This Stage 02–03 milestone project puts Go's interface design, sentinel and wrapped errors, `encoding/csv`, and table-driven unit tests to work together.

## Problem Statement

Build an expense tracker whose business logic depends **only** on a `Store` interface:

- Record expenses with integer cents (never `float64` for money), category, description, and date.
- Compute monthly totals overall and grouped by category.
- Export filtered expenses to CSV (`encoding/csv`).
- Reject bad input (zero/negative amounts, empty category, bad dates) with clear wrapped sentinel errors.
- Swap JSON file storage for an in-memory store in tests without changing a single line of business logic.

## Module Layout

```text
expenses/
├── go.mod
├── expense.go        Domain types, sentinel errors, Store interface, Service logic
├── json_store.go     Atomic JSON-file implementation of Store
├── main.go           CLI subcommands (add, summary, export)
└── expense_test.go   In-memory Store + table-driven tests for validation, totals, CSV
```

```bash
mkdir expenses && cd expenses
go mod init example.com/expenses
```

## Step 1: Domain, Interface & Service (`expense.go`)

Notice how `Service` knows nothing about files, JSON, or flags. It accepts a small `Store` interface and returns structured, inspectable errors wrapped with `%w`.

```go
package main

import (
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"maps"
	"slices"
	"strconv"
	"strings"
	"time"
)

var (
	ErrInvalidAmount   = errors.New("amount must be greater than zero")
	ErrEmptyCategory   = errors.New("category must not be empty")
	ErrInvalidMonth    = errors.New("month must be between 1 and 12")
	ErrExpenseNotFound = errors.New("expense not found")
)

type Expense struct {
	ID          int       `json:"id"`
	Date        time.Time `json:"date"`
	Category    string    `json:"category"`
	Description string    `json:"description"`
	AmountCents int64     `json:"amount_cents"`
}

// Store abstracts persistence so business logic works identically with JSON files,
// SQLite/Postgres, or in-memory test doubles.
type Store interface {
	List() ([]Expense, error)
	SaveAll([]Expense) error
}

type Service struct {
	store Store
}

func NewService(s Store) *Service {
	return &Service{store: s}
}

func (s *Service) Add(date time.Time, category, desc string, amountCents int64) (Expense, error) {
	if amountCents <= 0 {
		return Expense{}, fmt.Errorf("add expense (%d cents): %w", amountCents, ErrInvalidAmount)
	}
	category = strings.ToLower(strings.TrimSpace(category))
	if category == "" {
		return Expense{}, fmt.Errorf("add expense: %w", ErrEmptyCategory)
	}

	items, err := s.store.List()
	if err != nil {
		return Expense{}, fmt.Errorf("load expenses: %w", err)
	}

	nextID := 1
	for _, e := range items {
		if e.ID >= nextID {
			nextID = e.ID + 1
		}
	}

	e := Expense{
		ID:          nextID,
		Date:        date.UTC(),
		Category:    category,
		Description: strings.TrimSpace(desc),
		AmountCents: amountCents,
	}
	items = append(items, e)
	if err := s.store.SaveAll(items); err != nil {
		return Expense{}, fmt.Errorf("save expenses: %w", err)
	}
	return e, nil
}

type MonthlyReport struct {
	Year       int
	Month      time.Month
	TotalCents int64
	ByCategory map[string]int64
	Count      int
}

func (s *Service) MonthlySummary(year int, month time.Month) (MonthlyReport, error) {
	if month < time.January || month > time.December {
		return MonthlyReport{}, fmt.Errorf("summary %d-%d: %w", year, month, ErrInvalidMonth)
	}
	items, err := s.store.List()
	if err != nil {
		return MonthlyReport{}, fmt.Errorf("load expenses: %w", err)
	}

	rep := MonthlyReport{
		Year:       year,
		Month:      month,
		ByCategory: make(map[string]int64),
	}
	for _, e := range items {
		if e.Date.Year() == year && e.Date.Month() == month {
			rep.TotalCents += e.AmountCents
			rep.ByCategory[e.Category] += e.AmountCents
			rep.Count++
		}
	}
	return rep, nil
}

// ExportCSV writes all expenses (optionally filtered by category) to w.
func (s *Service) ExportCSV(w io.Writer, category string) error {
	items, err := s.store.List()
	if err != nil {
		return fmt.Errorf("load expenses: %w", err)
	}
	filter := strings.ToLower(strings.TrimSpace(category))

	cw := csv.NewWriter(w)
	if err := cw.Write([]string{"id", "date", "category", "description", "amount"}); err != nil {
		return fmt.Errorf("write csv header: %w", err)
	}
	for _, e := range items {
		if filter != "" && e.Category != filter {
			continue
		}
		row := []string{
			strconv.Itoa(e.ID),
			e.Date.Format("2006-01-02"),
			e.Category,
			e.Description,
			FormatCents(e.AmountCents),
		}
		if err := cw.Write(row); err != nil {
			return fmt.Errorf("write csv row %d: %w", e.ID, err)
		}
	}
	cw.Flush()
	if err := cw.Error(); err != nil {
		return fmt.Errorf("flush csv: %w", err)
	}
	return nil
}

// ParseAmountCents parses "12.50" or "12" into exact integer cents without float rounding drift.
func ParseAmountCents(raw string) (int64, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" || strings.HasPrefix(raw, "-") {
		return 0, fmt.Errorf("parse %q: %w", raw, ErrInvalidAmount)
	}
	wholeStr, fracStr, hasDot := strings.Cut(raw, ".")
	if wholeStr == "" {
		wholeStr = "0"
	}
	whole, err := strconv.ParseInt(wholeStr, 10, 64)
	if err != nil || whole < 0 {
		return 0, fmt.Errorf("parse %q: %w", raw, ErrInvalidAmount)
	}
	var frac int64
	if hasDot {
		if len(fracStr) == 0 || len(fracStr) > 2 {
			return 0, fmt.Errorf("parse %q (use at most 2 decimals): %w", raw, ErrInvalidAmount)
		}
		if len(fracStr) == 1 {
			fracStr += "0"
		}
		frac, err = strconv.ParseInt(fracStr, 10, 64)
		if err != nil || frac < 0 {
			return 0, fmt.Errorf("parse %q: %w", raw, ErrInvalidAmount)
		}
	}
	total := whole*100 + frac
	if total <= 0 {
		return 0, fmt.Errorf("parse %q: %w", raw, ErrInvalidAmount)
	}
	return total, nil
}

func FormatCents(cents int64) string {
	return fmt.Sprintf("%d.%02d", cents/100, cents%100)
}

func SortedCategories(m map[string]int64) []string {
	return slices.Sorted(maps.Keys(m))
}
```

## Step 2: JSON File Store (`json_store.go`)

```go
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

type JSONStore struct {
	path string
}

func NewJSONStore(path string) *JSONStore {
	return &JSONStore{path: path}
}

func (s *JSONStore) List() ([]Expense, error) {
	data, err := os.ReadFile(s.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", s.path, err)
	}
	if len(strings.TrimSpace(string(data))) == 0 {
		return nil, nil
	}
	var out []Expense
	if err := json.Unmarshal(data, &out); err != nil {
		return nil, fmt.Errorf("decode %s: %w", s.path, err)
	}
	return out, nil
}

func (s *JSONStore) SaveAll(items []Expense) error {
	data, err := json.MarshalIndent(items, "", "  ")
	if err != nil {
		return fmt.Errorf("encode expenses: %w", err)
	}
	data = append(data, '\n')

	tmp, err := os.CreateTemp(filepath.Dir(s.path), ".expenses-*.tmp")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	ok := false
	defer func() {
		if !ok {
			_ = os.Remove(tmpName)
		}
	}()

	if _, err := tmp.Write(data); err != nil {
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
	if err := os.Rename(tmpName, s.path); err != nil {
		return err
	}
	ok = true
	return nil
}
```

## Step 3: CLI Entry Point (`main.go`)

```go
package main

import (
	"flag"
	"fmt"
	"os"
	"time"
)

func main() {
	root := flag.NewFlagSet("expenses", flag.ExitOnError)
	filePath := root.String("file", "expenses.json", "path to JSON expense store")
	_ = root.Parse(os.Args[1:])

	args := root.Args()
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: expenses [-file path] <add|summary|export> [flags]")
		os.Exit(2)
	}

	svc := NewService(NewJSONStore(*filePath))

	switch args[0] {
	case "add":
		fs := flag.NewFlagSet("add", flag.ExitOnError)
		cat := fs.String("cat", "", "expense category (required)")
		desc := fs.String("desc", "", "description")
		amt := fs.String("amount", "", "amount in dollars, e.g. 14.95")
		dateStr := fs.String("date", time.Now().Format("2006-01-02"), "date YYYY-MM-DD")
		_ = fs.Parse(args[1:])

		cents, err := ParseAmountCents(*amt)
		if err != nil {
			fatal(err)
		}
		d, err := time.Parse("2006-01-02", *dateStr)
		if err != nil {
			fatal(fmt.Errorf("invalid -date %q: %w", *dateStr, err))
		}
		exp, err := svc.Add(d, *cat, *desc, cents)
		if err != nil {
			fatal(err)
		}
		fmt.Printf("recorded #%d [%s] $%s (%s)\n", exp.ID, exp.Category, FormatCents(exp.AmountCents), exp.Description)

	case "summary":
		now := time.Now()
		fs := flag.NewFlagSet("summary", flag.ExitOnError)
		year := fs.Int("year", now.Year(), "report year")
		month := fs.Int("month", int(now.Month()), "report month (1-12)")
		_ = fs.Parse(args[1:])

		rep, err := svc.MonthlySummary(*year, time.Month(*month))
		if err != nil {
			fatal(err)
		}
		fmt.Printf("Summary %04d-%02d (%d items): total $%s\n", rep.Year, rep.Month, rep.Count, FormatCents(rep.TotalCents))
		for _, cat := range SortedCategories(rep.ByCategory) {
			fmt.Printf("  %-14s $%s\n", cat, FormatCents(rep.ByCategory[cat]))
		}

	case "export":
		fs := flag.NewFlagSet("export", flag.ExitOnError)
		cat := fs.String("cat", "", "optional category filter")
		_ = fs.Parse(args[1:])
		if err := svc.ExportCSV(os.Stdout, *cat); err != nil {
			fatal(err)
		}

	default:
		fatal(fmt.Errorf("unknown subcommand %q", args[0]))
	}
}

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "error:", err)
	os.Exit(1)
}
```

## Step 4: In-Memory Store & Table-Driven Tests (`expense_test.go`)

Because `Service` depends on `Store` instead of `os.ReadFile`, unit tests run in microseconds with zero disk I/O.

```go
package main

import (
	"bytes"
	"errors"
	"slices"
	"strings"
	"testing"
	"time"
)

type memStore struct {
	items []Expense
}

func (m *memStore) List() ([]Expense, error) {
	return slices.Clone(m.items), nil
}

func (m *memStore) SaveAll(items []Expense) error {
	m.items = slices.Clone(items)
	return nil
}

func TestParseAmountCents(t *testing.T) {
	tests := []struct {
		name    string
		input   string
		want    int64
		wantErr error
	}{
		{name: "whole dollars", input: "12", want: 1200},
		{name: "single decimal", input: "12.5", want: 1250},
		{name: "two decimals", input: "0.99", want: 99},
		{name: "zero rejected", input: "0.00", wantErr: ErrInvalidAmount},
		{name: "negative rejected", input: "-5.00", wantErr: ErrInvalidAmount},
		{name: "three decimals rejected", input: "1.234", wantErr: ErrInvalidAmount},
		{name: "non numeric rejected", input: "abc", wantErr: ErrInvalidAmount},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			got, err := ParseAmountCents(tc.input)
			if tc.wantErr != nil {
				if !errors.Is(err, tc.wantErr) {
					t.Fatalf("ParseAmountCents(%q) err = %v, want %v", tc.input, err, tc.wantErr)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got != tc.want {
				t.Fatalf("ParseAmountCents(%q) = %d, want %d", tc.input, got, tc.want)
			}
		})
	}
}

func TestMonthlySummaryAndCSV(t *testing.T) {
	svc := NewService(&memStore{})
	dec := func(day int) time.Time { return time.Date(2026, time.December, day, 0, 0, 0, 0, time.UTC) }

	if _, err := svc.Add(dec(1), "Food", "Coffee", 450); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Add(dec(3), "food", "Lunch", 1550); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Add(dec(5), "Transit", "Metro pass", 3200); err != nil {
		t.Fatal(err)
	}
	// Different month should be excluded from December summary.
	if _, err := svc.Add(time.Date(2026, time.November, 28, 0, 0, 0, 0, time.UTC), "Food", "Dinner", 2500); err != nil {
		t.Fatal(err)
	}

	rep, err := svc.MonthlySummary(2026, time.December)
	if err != nil {
		t.Fatalf("MonthlySummary: %v", err)
	}
	if rep.TotalCents != 5200 || rep.Count != 3 {
		t.Fatalf("got total=%d count=%d, want 5200 / 3", rep.TotalCents, rep.Count)
	}
	if rep.ByCategory["food"] != 2000 || rep.ByCategory["transit"] != 3200 {
		t.Fatalf("unexpected category breakdown: %+v", rep.ByCategory)
	}

	var buf bytes.Buffer
	if err := svc.ExportCSV(&buf, "food"); err != nil {
		t.Fatalf("ExportCSV: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 4 { // header + 3 food rows across both months
		t.Fatalf("expected 4 CSV lines, got %d:\n%s", len(lines), buf.String())
	}
}
```

## Run and Verify

```bash
go run . add -cat food -desc "Espresso" -amount 4.50
go run . add -cat books -desc "Go Systems" -amount 39.00
go run . summary
go run . export > report.csv
go vet ./... && go test -v -cover ./...
```

## Check Yourself

1. Can you swap `NewJSONStore` for `memStore` (or a future SQLite store) without editing `Service`?
2. What context does each returned error add as it bubbles up from `Store` -> `Service` -> `main`?
3. Why did we parse decimal money strings directly into `int64` cents instead of `strconv.ParseFloat`?

## Stretch Extensions

- Add a `delete -id N` method on `Service` returning `ErrExpenseNotFound` when missing.
- Add monthly budget limits per category and warn when spending exceeds 80%.
- Implement a `CSVStore` that satisfies the exact same `Store` interface.

## Related Chapters

- [Interfaces](../04-generics/26-interfaces.md)
- [Error Wrapping](../05-errors/34-error-wrapping.md)
- [Testing Fundamentals](../06-testing/36-testing-fundamentals.md)
- [Previous Milestone: To-do CLI](100t-todo-cli.md)
- [Next Milestone: Concurrent Site Checker](100v-concurrent-site-checker.md)
