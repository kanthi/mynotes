---
title: '100t Project: JSON-Backed To-do CLI'
---

# 100t Build a JSON-Backed To-do CLI

This Stage 01 milestone project turns core Go syntax — slices, structs, `encoding/json`, `flag.FlagSet` subcommands, and atomic file I/O — into a fast, zero-dependency task manager you can use every day.

## Problem Statement

Build a CLI tool named `todo` with four subcommands:

- `add <title>` — append a new task and assign the next monotonically increasing ID.
- `list [-all]` — list open tasks (or all tasks including completed ones).
- `complete <id>` — mark a task done with a completion timestamp.
- `delete <id>` — remove a task by ID.

Persist tasks to a JSON file (`-file`, default `todos.json`) using an atomic write-and-rename so a crash mid-write never corrupts your list.

> [!TIP]
> Start building this halfway through Volume I Basics rather than waiting until you finish every chapter. Read the brief, try writing your own version first, and compare afterward.

## Module Layout

```text
todo/
├── go.mod
├── store.go        Task model, JSON load/save (atomic temp + rename)
├── main.go         Subcommand dispatch (flag.FlagSet) & output formatting
└── store_test.go   Unit tests for CRUD and persistence
```

```bash
mkdir todo && cd todo
go mod init example.com/todo
```

## Step 1: Model and Atomic JSON Store (`store.go`)

Writing directly to `todos.json` with `os.WriteFile` truncates the file before writing new bytes. If the process is killed mid-write, the file is left empty or half-written. Writing to a sibling temporary file and calling `os.Rename` makes updates atomic on POSIX filesystems.

```go
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

var (
	ErrNotFound   = errors.New("task not found")
	ErrEmptyTitle = errors.New("task title must not be empty")
)

type Task struct {
	ID          int        `json:"id"`
	Title       string     `json:"title"`
	Done        bool       `json:"done"`
	CreatedAt   time.Time  `json:"created_at"`
	CompletedAt *time.Time `json:"completed_at,omitempty"`
}

type List struct {
	Tasks []Task
}

func Load(path string) (*List, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return &List{}, nil
	}
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", path, err)
	}
	if len(strings.TrimSpace(string(data))) == 0 {
		return &List{}, nil
	}

	var tasks []Task
	if err := json.Unmarshal(data, &tasks); err != nil {
		return nil, fmt.Errorf("parse %s: %w", path, err)
	}
	return &List{Tasks: tasks}, nil
}

func (l *List) Save(path string) error {
	data, err := json.MarshalIndent(l.Tasks, "", "  ")
	if err != nil {
		return fmt.Errorf("marshal tasks: %w", err)
	}
	data = append(data, '\n')

	dir := filepath.Dir(path)
	tmp, err := os.CreateTemp(dir, ".todo-*.tmp")
	if err != nil {
		return fmt.Errorf("create temp file: %w", err)
	}
	tmpPath := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpPath)
		}
	}()

	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("write temp file: %w", err)
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("sync temp file: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("close temp file: %w", err)
	}
	if err := os.Rename(tmpPath, path); err != nil {
		return fmt.Errorf("replace %s: %w", path, err)
	}
	cleanup = false
	return nil
}

func (l *List) Add(title string, now time.Time) (Task, error) {
	title = strings.TrimSpace(title)
	if title == "" {
		return Task{}, ErrEmptyTitle
	}
	nextID := 1
	for _, t := range l.Tasks {
		if t.ID >= nextID {
			nextID = t.ID + 1
		}
	}
	t := Task{ID: nextID, Title: title, CreatedAt: now.UTC()}
	l.Tasks = append(l.Tasks, t)
	return t, nil
}

func (l *List) Complete(id int, now time.Time) error {
	for i := range l.Tasks {
		if l.Tasks[i].ID == id {
			ts := now.UTC()
			l.Tasks[i].Done = true
			l.Tasks[i].CompletedAt = &ts
			return nil
		}
	}
	return fmt.Errorf("id %d: %w", id, ErrNotFound)
}

func (l *List) Delete(id int) error {
	idx := slices.IndexFunc(l.Tasks, func(t Task) bool { return t.ID == id })
	if idx == -1 {
		return fmt.Errorf("id %d: %w", id, ErrNotFound)
	}
	l.Tasks = slices.Delete(l.Tasks, idx, idx+1)
	return nil
}
```

## Step 2: Subcommands and Flags (`main.go`)

Isolate CLI execution inside `run(args, stdout, stderr)` so the command-line layer is directly testable without spawning subprocesses.

```go
package main

import (
	"flag"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"time"
)

func main() {
	if err := run(os.Args[1:], os.Stdout, os.Stderr); err != nil {
		fmt.Fprintln(os.Stderr, "error:", err)
		os.Exit(1)
	}
}

func run(args []string, stdout, stderr io.Writer) error {
	root := flag.NewFlagSet("todo", flag.ContinueOnError)
	root.SetOutput(stderr)
	filePath := root.String("file", "todos.json", "path to JSON task file")
	if err := root.Parse(args); err != nil {
		return err
	}

	rest := root.Args()
	if len(rest) == 0 {
		fmt.Fprintln(stderr, "usage: todo [-file path] <add|list|complete|delete> [args]")
		return fmt.Errorf("missing subcommand")
	}

	list, err := Load(*filePath)
	if err != nil {
		return err
	}

	switch rest[0] {
	case "add":
		title := strings.Join(rest[1:], " ")
		task, err := list.Add(title, time.Now())
		if err != nil {
			return err
		}
		if err := list.Save(*filePath); err != nil {
			return err
		}
		fmt.Fprintf(stdout, "added #%d: %s\n", task.ID, task.Title)
		return nil

	case "list":
		fs := flag.NewFlagSet("list", flag.ContinueOnError)
		fs.SetOutput(stderr)
		showAll := fs.Bool("all", false, "include completed tasks")
		if err := fs.Parse(rest[1:]); err != nil {
			return err
		}
		for _, t := range list.Tasks {
			if t.Done && !*showAll {
				continue
			}
			mark := " "
			if t.Done {
				mark = "x"
			}
			fmt.Fprintf(stdout, "[%s] #%d %s\n", mark, t.ID, t.Title)
		}
		return nil

	case "complete":
		id, err := parseID(rest[1:])
		if err != nil {
			return err
		}
		if err := list.Complete(id, time.Now()); err != nil {
			return err
		}
		if err := list.Save(*filePath); err != nil {
			return err
		}
		fmt.Fprintf(stdout, "completed #%d\n", id)
		return nil

	case "delete":
		id, err := parseID(rest[1:])
		if err != nil {
			return err
		}
		if err := list.Delete(id); err != nil {
			return err
		}
		if err := list.Save(*filePath); err != nil {
			return err
		}
		fmt.Fprintf(stdout, "deleted #%d\n", id)
		return nil

	default:
		return fmt.Errorf("unknown subcommand %q", rest[0])
	}
}

func parseID(args []string) (int, error) {
	if len(args) != 1 {
		return 0, fmt.Errorf("expected a single numeric task ID")
	}
	id, err := strconv.Atoi(args[0])
	if err != nil || id <= 0 {
		return 0, fmt.Errorf("invalid task ID %q", args[0])
	}
	return id, nil
}
```

## Step 3: Unit Tests (`store_test.go`)

```go
package main

import (
	"errors"
	"path/filepath"
	"testing"
	"time"
)

func TestListLifecycle(t *testing.T) {
	path := filepath.Join(t.TempDir(), "todos.json")
	now := time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC)

	l, err := Load(path)
	if err != nil {
		t.Fatalf("Load missing file: %v", err)
	}

	first, err := l.Add("Read Slices blog post", now)
	if err != nil || first.ID != 1 {
		t.Fatalf("Add first = (%+v, %v)", first, err)
	}
	second, err := l.Add("Write unit tests", now)
	if err != nil || second.ID != 2 {
		t.Fatalf("Add second = (%+v, %v)", second, err)
	}

	if err := l.Complete(1, now.Add(time.Hour)); err != nil {
		t.Fatalf("Complete(1): %v", err)
	}
	if err := l.Save(path); err != nil {
		t.Fatalf("Save: %v", err)
	}

	reloaded, err := Load(path)
	if err != nil {
		t.Fatalf("Reload: %v", err)
	}
	if len(reloaded.Tasks) != 2 || !reloaded.Tasks[0].Done {
		t.Fatalf("unexpected reloaded tasks: %+v", reloaded.Tasks)
	}

	if err := reloaded.Delete(1); err != nil {
		t.Fatalf("Delete(1): %v", err)
	}
	if err := reloaded.Delete(99); !errors.Is(err, ErrNotFound) {
		t.Fatalf("expected ErrNotFound, got %v", err)
	}
}
```

## Run and Verify

```bash
go run . add "Read Go slices internals"
go run . add "Build expense tracker next"
go run . list
go run . complete 1
go run . list -all
go run . delete 1
go vet ./... && go test -v -cover ./...
```

## Check Yourself

1. Why does `Complete` loop with `for i := range l.Tasks` instead of `for _, task := range l.Tasks`?
2. Why does `Save` create the temporary file in `filepath.Dir(path)` instead of `os.TempDir()`? (Hint: cross-filesystem `rename(2)` returns `EXDEV`.)
3. What happens if you call `slices.Delete` on a slice containing pointer fields (`CompletedAt *time.Time`)? (Hint: Go 1.22+ `slices.Delete` zeroes vacated elements to avoid retaining pointers.)

## Stretch Extensions

- Add `-priority low|med|high` and `-due YYYY-MM-DD` flags to `add`.
- Add a `search <substring>` subcommand with case-insensitive filtering.
- Store the default file under `os.UserConfigDir()` when `-file` is omitted.

## Related Chapters

- [Learning Go in 2027](../01-foundations/01a-learning-path-2027.md)
- [Arrays & Slices](../02-core/15-arrays-slices.md)
- [Subcommands with FlagSet](../09-cli-tools-in-go/303-subcommands-flagset.md)
- [Next Milestone: Expense Tracker CLI](100u-expense-tracker-cli.md)
