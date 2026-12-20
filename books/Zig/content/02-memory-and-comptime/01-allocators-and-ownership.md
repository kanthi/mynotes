# Allocators and ownership

Many Zig APIs take an allocator explicitly. The caller chooses the allocation strategy and lifetime, which makes resource costs visible at call sites and allows the same function to run with different memory policies.

## Match allocator lifetime to data

![Zig explicit allocator passing and lifetime matching](../../images/diagram-zig-allocator-explicit-ownership.svg)

An arena allocator is useful when many temporary values share one lifetime and can be released together. A page allocator can serve simple long-lived allocations. A general-purpose allocator can help detect leaks and invalid frees during development, but it adds overhead and is not a substitute for ownership discipline.

Choose an allocator based on the data's lifetime and failure behavior. A request-scoped arena can simplify a server handler; a long-lived cache needs explicit eviction and ownership. Do not return a slice backed by an allocator that the function destroys before returning.

## Make ownership visible

Document which function allocates a result and which one frees it. Use `defer` for cleanup after a successful acquisition, and structure error paths so partial allocations are released. If a container owns its backing memory, make that relationship explicit in the API.

Test error paths and run allocator diagnostics in development. Allocation strategy is part of the function's contract, especially for libraries that do not control the caller's lifetime.
