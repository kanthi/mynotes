# Values, control flow, and types

Zig makes many decisions explicit at the point where they matter. A declaration states whether a binding can change, integer widths are visible, and implicit conversions are limited. This helps systems code remain readable when layout and overflow behavior affect correctness.

## Prefer explicit types at boundaries

Use inferred types for local expressions when the result is obvious, and explicit types for public APIs, serialized data, and arithmetic with hardware or file formats. Integer casts should communicate whether a value is checked, truncated, or widened. Silent narrowing is a common source of bugs in packet parsing and size calculations.

## Control flow can produce values

Conditionals and switches can be expressions, which lets code assign a result while keeping branches visible. Exhaustive switches over enums help a compiler identify cases that must be revisited after a type grows. `defer` and `errdefer` provide lexical cleanup, but the scope and ownership of the resource must remain clear.

Compile-time evaluation can specialize code based on types or constants. It is powerful for generated tables and generic algorithms, but code that moves too much work into compile time can make diagnostics and build times harder to manage.

Zig evolves quickly. Pin a compiler version for a project, consult the matching language reference, and avoid mixing snippets from different releases without checking syntax and standard-library APIs.
