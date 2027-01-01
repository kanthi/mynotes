# Compiler Errors & Fixes Reference

Blood's compiler checks ownership, exhaustiveness, typed effects, error handling, and refinement invariants before generating machine code. This reference maps the most common compiler errors and runtime test diagnostics to their root cause and minimal fix.

## Ownership & Value Lifetimes

| Error / Diagnostic | What Happened | How to Fix It |
| :--- | :--- | :--- |
| `use_after_move` | You handed ownership of a value to another function with `move x` and then tried to read or mutate `x` afterward | Compute what you need *before* the `move`, change the callee to borrow (`x: T` or `view T`) instead of consuming, or pass an explicit `.clone()` if a copy is truly required |
| Missing call-site `mut` or `move` | Callee expects `mut` or `move` parameter, but caller passed `x` bare | Write `mut x` or `move x` explicitly at the call site so ownership transfer is visible when reading the caller |
| Unconsumed `linear` value | A `linear` resource (file handle, lock, transaction token) went out of scope without being consumed | Pass it to its closing/committing function (`move token`) on every branch, or attach `defer` / `errdefer` cleanup |

### Example: Fixing `use_after_move`

```blood
// Broken: reading `jobs` after `move jobs` triggers `use_after_move`
// finish(move jobs)
// assert size(jobs) == 1

// Fixed: measure before handing off, or borrow instead of moving
assert size(jobs) == 1
finish(move jobs)
```

## Effects, Capabilities & Typed Errors

| Error / Diagnostic | What Happened | How to Fix It |
| :--- | :--- | :--- |
| `service_wiring` / `missing_provider` | Called a function with `needs { S }` outside any `provide { ... }` block that supplies `S`, **or** omitted `allow_ffi: true` on a direct `Dep` (such as `ui.app` alongside `ui` when providing `ui.WindowHost`) | Add `needs { S }` to the enclosing function, wrap the call in `provide { S.Live } { ... }` (or `MemFs` / `Clock.Fixed` in tests), or add `allow_ffi: true` to every direct FFI `Dep` in `package.blood` |
| `unhandled_failure` | Called a fallible function (for example `std.sys.Fs.read_text`, which can fail with `std.sys.IoError` and `std.Malformed`) without listing all its error types in `fails { ... }` or handling them | Add the missing error type to `fails { ... }`, provide a fallback with `??`, or handle specific errors with `try { ... } catch { ... }` |
| `host effects require native execution` | Ran `blood test --engine vm` on a test that uses host effects (including `std.sys.Fs` / `std.sys.MemFs`) | Run `blood test` without `--engine vm` so the compiler selects the native test engine automatically |
| Duplicate provider | Two layers for the same `service` were supplied in the same `provide` block | Keep exactly one layer per service in each `provide` scope; nest an inner `provide` block to override temporarily |

### Subtlety: `?` vs. `??` vs. `try / catch`

- **`read_job() ?? "empty"`** substitutes `"empty"` for **any** failure in `fails`—it hides both a missing file (`std.sys.IoError`) and invalid UTF-8 (`std.Malformed`) alike.
- **`read_job()?`** propagates the exact error upward (or fails a `test` block immediately).
- **`try { ... } catch { ... }`** lets an application distinguish specific error variants and recover selectively.

## Pattern Matching, Namespaces & Types

| Error / Diagnostic | What Happened | How to Fix It |
| :--- | :--- | :--- |
| `non_exhaustive_match` | A `match` expression omitted one or more `enum` variants (flagged at compile time even if the omitted variant is never constructed at runtime) | Add the missing variant branch (e.g. `.Queued => "waiting"`) or an explicit wildcard `_ => ...` |
| `duplicate_definition` | Two types or functions with the same name exist in the same `namespace` | Remove the duplicate declaration or move one into a separate namespace/module |
| Ambiguous integer literal | Bare integer (`7`, `42`) has no default type in Blood | Add a suffix (`7u64`, `42i64`), annotate the binding (`let n: u64 = 7`), or pass it to a typed parameter |
| Refinement check failure (`.check`) | Constructed a `where`-constrained struct with values that violate its predicate | Validate inputs at the boundary before constructing, and handle the failure returned by `.check?` |
| `@budget` violation (`heap_budget_exceeded` / `buffer_copy_budget_exceeded`) | A hot path allocated on the heap or copied a buffer beyond its `@budget(...)` limit | Replace `.clone()` with `view T`, pre-allocate buffers outside loops, or use an `Arena` |

## Pre-1.0 Upgrade Traps

Because Blood is pre-alpha, syntax interpretations can tighten between minor releases. One real-world example between `0.0.25` and `0.0.26` involved pattern matching on a struct field that shared its name with a constant (`PORT = 8080`):

- Shorthand `Server.Tcp { PORT }` changed from comparing against the constant `PORT` to binding a fresh local variable named `PORT`—silently accepting port `3000` instead of only `8080`.
- Writing the explicit field comparison `Server.Tcp { PORT: PORT }` (or an explicit `if port == PORT` guard) preserved the intended check across both compiler versions.

**Upgrade hygiene rule:** Pin `toolchain` in `package.blood`, and before upgrading to a new Blood release, run tests that verify **both** inputs your app should accept and invalid inputs your app must reject.
