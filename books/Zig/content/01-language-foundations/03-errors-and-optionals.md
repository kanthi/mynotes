# Errors and optional values

Zig distinguishes a value that may be absent from a computation that may fail. Optional types represent the first case; error unions represent the second. This distinction makes APIs easier to read and encourages callers to handle failure intentionally.

## Use optionals for absence

An optional value is appropriate when a result may simply not exist, such as a missing lookup. The caller must unwrap it or handle the `null` case. Do not use an optional to hide an operational error like a failed disk read; that loses information needed to recover.

## Use errors for failed work

Return an error when a function cannot meet its contract. Propagate an error with `try` when the caller should decide what to do, or catch it where the program has enough context to recover or add useful diagnostics. Keep error sets narrow for public interfaces when that improves documentation.

Use `errdefer` for cleanup that should happen only if a function exits with an error. Pair each allocation with a clear owner and ensure the cleanup path is exercised in tests. Error handling is part of resource safety, not only a reporting style.
