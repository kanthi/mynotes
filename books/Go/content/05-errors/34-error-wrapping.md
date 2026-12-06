---
title: Wrapping and Inspecting Errors
---

# Wrapping and Inspecting Errors

## Overview

Go 1.13 introduced error wrapping (`%w`), and Go 1.20 extended it to multi-error trees (`errors.Join`), allowing you to attach context while keeping every underlying sentinel or typed error inspectable via `errors.Is` and `errors.As`.

![Go Error Wrapping Chains and Multi-Error Trees](../../images/diagram-go-error-wrap-chain.svg)

## Wrapping Errors

```go
originalErr := errors.New("file not found")

// %w wraps the error
wrappedErr := fmt.Errorf("loading config: %w", originalErr)

// The error chain: wrappedErr -> originalErr
```

## Unwrapping

```go
err := fmt.Errorf("outer: %w",
    fmt.Errorf("middle: %w",
        errors.New("inner")))

inner := errors.Unwrap(err)  // middle: inner
```

## errors.Is

Check if any error in the chain matches:

```go
var ErrNotFound = errors.New("not found")

err := fmt.Errorf("user lookup: %w", ErrNotFound)

if errors.Is(err, ErrNotFound) {
    // Handle not found
}
```

## errors.As

Extract specific error types:

```go
type ValidationError struct {
    Field string
}

func (e *ValidationError) Error() string {
    return "validation: " + e.Field
}

err := fmt.Errorf("processing: %w", &ValidationError{Field: "email"})

var valErr *ValidationError
if errors.As(err, &valErr) {
    fmt.Println("Invalid field:", valErr.Field)
}
```

## Keep internal errors inside the service boundary

Wrapping with `%w` makes the wrapped error part of the caller-visible contract: callers can inspect it with `errors.Is` or `errors.As`. That is useful inside a package and across service layers when the classification is intentional. At an HTTP, RPC, or command-line boundary, translate internal failures into stable public outcomes instead of returning database messages, filesystem paths, SQL text, or credentials to the client.

Log the detailed error once with request or operation context, then return a deliberately small response. Do not turn an error into a string and compare it later; classify it with `errors.Is` or `errors.As` before constructing the public status or error code.

```go
func publicProblem(err error) (int, string) {
	var validation *ValidationError
	if errors.As(err, &validation) {
		return http.StatusBadRequest, "invalid_request"
	}
	if errors.Is(err, ErrNotFound) {
		return http.StatusNotFound, "not_found"
	}
	return http.StatusInternalServerError, "internal_error"
}
```

The mapping should be explicit and testable. Preserve diagnostic detail in logs and traces, but avoid exposing it in responses that cross a trust boundary.

## Custom Wrappers

```go
type WrappedError struct {
    Context string
    Err     error
}

func (e *WrappedError) Error() string {
    return fmt.Sprintf("%s: %v", e.Context, e.Err)
}

func (e *WrappedError) Unwrap() error {
    return e.Err
}
```

## Best Practices

```go
// Add context when crossing boundaries
func LoadUser(id int) (*User, error) {
    data, err := db.Query(id)
    if err != nil {
        return nil, fmt.Errorf("LoadUser(%d): %w", id, err)
    }
    return parse(data)
}
```

## Summary

| Function | Purpose |
|----------|---------|
| `fmt.Errorf("%w", err)` | Wrap error |
| `errors.Unwrap(err)` | Get wrapped error |
| `errors.Is(err, target)` | Check chain for match |
| `errors.As(err, &target)` | Extract typed error |

## Related Topics
- [Errors as Values](33-errors-values.md)
- [panic, recover, and Failure Modes](35-panic-recover.md)

## Worked example

Deep wrap chain with `Is`, `As`, and manual `Unwrap` walking.

Save as `main.go`. Then:

```bash
go mod init example
go run .
```

```go
package main

import (
	"errors"
	"fmt"
)

var ErrNotFound = errors.New("not found")

type HTTPError struct {
	Code int
	Err  error
}

func (e *HTTPError) Error() string {
	return fmt.Sprintf("http %d: %v", e.Code, e.Err)
}

func (e *HTTPError) Unwrap() error { return e.Err }

func storeGet(key string) error {
	if key == "" {
		return ErrNotFound
	}
	return nil
}

func serviceGet(key string) error {
	if err := storeGet(key); err != nil {
		return fmt.Errorf("service.get(%q): %w", key, err)
	}
	return nil
}

func handlerGet(key string) error {
	if err := serviceGet(key); err != nil {
		return &HTTPError{Code: 404, Err: err}
	}
	return nil
}

func main() {
	err := handlerGet("")
	fmt.Println("chain:", err)
	fmt.Println("Is NotFound:", errors.Is(err, ErrNotFound))

	var he *HTTPError
	if errors.As(err, &he) {
		fmt.Println("As HTTPError code:", he.Code)
	}

	fmt.Print("unwrap walk:")
	for e := err; e != nil; e = errors.Unwrap(e) {
		fmt.Printf(" -> %v", e)
	}
	fmt.Println()
}
```

**Expected output:**

```text
chain: http 404: service.get(""): not found
Is NotFound: true
As HTTPError code: 404
unwrap walk: -> http 404: service.get(""): not found -> service.get(""): not found -> not found
```

## More examples

`errors.Join` + `Is`: each joined error stays inspectable.

```go
package main

import (
	"errors"
	"fmt"
)

var (
	ErrName = errors.New("missing name")
	ErrAge  = errors.New("invalid age")
)

func validate(name string, age int) error {
	var errs error
	if name == "" {
		errs = errors.Join(errs, ErrName)
	}
	if age < 0 {
		errs = errors.Join(errs, ErrAge)
	}
	return errs
}

func main() {
	err := fmt.Errorf("signup: %w", validate("", -3))
	fmt.Println(err)
	fmt.Println("Is name:", errors.Is(err, ErrName))
	fmt.Println("Is age:", errors.Is(err, ErrAge))
	fmt.Println("Is notfound:", errors.Is(err, errors.New("not found")))
}
```

**Expected output:**

```text
signup: missing name
invalid age
Is name: true
Is age: true
Is notfound: false
```

## Runnable example

Save as `main.go`. Then:

```bash
go mod init example
go run .
```

```go
package main

import (
	"errors"
	"fmt"
)

var ErrNotFound = errors.New("not found")

type ValidationError struct {
	Field string
}

func (e *ValidationError) Error() string {
	return "validation: " + e.Field
}

type WrappedError struct {
	Context string
	Err     error
}

func (e *WrappedError) Error() string {
	return fmt.Sprintf("%s: %v", e.Context, e.Err)
}

func (e *WrappedError) Unwrap() error { return e.Err }

func loadUser(id int) error {
	if id == 0 {
		return fmt.Errorf("user lookup: %w", ErrNotFound)
	}
	if id < 0 {
		return fmt.Errorf("processing: %w", &ValidationError{Field: "id"})
	}
	return nil
}

func main() {
	err := loadUser(0)
	fmt.Println("wrapped:", err)
	fmt.Println("Is NotFound:", errors.Is(err, ErrNotFound))
	fmt.Println("Unwrap once:", errors.Unwrap(err))

	err = loadUser(-1)
	var ve *ValidationError
	if errors.As(err, &ve) {
		fmt.Println("As ValidationError field:", ve.Field)
	}

	// Custom Unwrap still participates in Is/As chains.
	chain := &WrappedError{
		Context: "handler",
		Err:     fmt.Errorf("service: %w", ErrNotFound),
	}
	fmt.Println("custom wrap:", chain)
	fmt.Println("Is through custom wrap:", errors.Is(chain, ErrNotFound))
}
```

**Expected output:**

```text
wrapped: user lookup: not found
Is NotFound: true
Unwrap once: not found
As ValidationError field: id
custom wrap: handler: service: not found
Is through custom wrap: true
```

**What to notice:** `%w` builds a chain; `errors.Is` walks that chain for sentinel equality, `errors.As` extracts a concrete type. Implementing `Unwrap() error` opts your type into the same machinery.

**Try next:** Nest three layers of `fmt.Errorf("%w")` and walk with a loop on `errors.Unwrap`; try `errors.Join` of two validation failures and inspect with `errors.Is`.
