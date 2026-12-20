# Comptime and metaprogramming

Zig can evaluate expressions during compilation, including code that depends on types. This enables generic functions, compile-time checks, generated lookup tables, and specialized implementations without introducing a separate macro language.

## Use compile-time work to clarify invariants

Compile-time loops can construct tables or validate constants. Type reflection can let a generic routine inspect fields or declarations. Prefer this when it removes repetitive boilerplate or checks a constraint before the program runs.

Metaprogramming should leave a comprehensible generated result. If a compile-time helper hides control flow, produces unreadable diagnostics, or increases build time substantially, a normal function or generated source file may be easier to maintain.

## Keep build and runtime responsibilities separate

![Zig comptime vs runtime execution boundary](../../images/diagram-zig-comptime-vs-runtime.svg)

Build scripts can select targets, options, and dependencies. Runtime code should not depend on accidental properties of the machine that performed the build. Pin compiler versions and make build inputs explicit so a CI build and a developer build agree.

Because the language and build APIs evolve, check examples against the pinned compiler release. Keep a small compile-time test that exercises the generic case and boundary types.
