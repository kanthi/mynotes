# Profiling, `@budget` Gates & Hot-Path Optimization

Systems performance regressions rarely announce themselves in unit tests—an accidental `.clone()`, an unannotated slice copy, or a spilled struct can double tail latency while every functional assertion stays green. Blood treats performance verification as a first-class compiler workflow.

## 1. Mechanical Allocation Gates (`@budget`)

Attach `@budget` to a private test wrapper around any latency-critical parser, codec, or inner loop:

```blood
@budget(max_heap_allocs: 0, max_buffer_copies: 0)
fn bench_hot_parse(input: str) -> u64 {
    let bytes = input.as_bytes()
    let count = 0u64
    for i in 0..bytes.len() {
        if bytes[i] == b'\n' {
            count += 1u64
        }
    }
    count
}

test "line counter stays strictly zero-alloc" {
    assert bench_hot_parse("a\nb\nc\n") == 3
}
```

If a future refactor accidentally inserts a heap allocation or buffer copy inside `bench_hot_parse`, `blood test` traps immediately at the exact offending line with `heap_budget_exceeded` or `buffer_copy_budget_exceeded`.

## 2. Hardware-Counter Profiling & Regression CI (`blood profile`)

Blood's built-in profiler records hardware instruction counts, heap allocations, and buffer copies—and supports baseline diffing that exits with **code 2** on regression:

```bash
# Save a baseline profile for a named entry point
blood profile my_pkg.parse_entry --save baseline

# After refactoring, compare against the saved baseline (exits 2 if insns/allocs/copies regress)
blood profile my_pkg.parse_entry --compare baseline

# Inspect assembly and remaining runtime traps/spills for a hot function
blood profile my_pkg.parse_entry --fn parse_line --asm --static
```

## 3. Release Build Flags & CPU Targeting

- **`blood build --release`:** Compiles with **LLVM `-O3`** (matching `rustc --release` and `clang -O3`).
- **`--lto=thin`:** Enables ThinLTO for cross-module inlining and dead-code elimination.
- **`BLOOD_CPU=generic`:** Targets baseline x86-64/arm64 instructions when distributing binaries to CPUs older than Intel Haswell / AMD Zen (Linux x86-64 defaults to `x86-64-v3` with AVX2/BMI2).

## Hot-Path Optimization Checklist

1. **Borrow with `view str` and `get_view`:** Never call `Vec.get(i)` or `Map.get(k)` inside a hot loop when a read-only borrow suffices.
2. **Exploit 23-byte SSO:** Keep short keys, tags, and tokens under 23 bytes so `str` stays inline on the stack with zero heap traffic.
3. **Switch to `@derive(Copy, std.SoA)`:** For numeric or simulation loops that touch a subset of struct fields, columnar layout unlocks L1 cache density and auto-vectorization.
4. **Use `provide { std.mem.Arena }`:** Batch ephemeral per-request scratch allocations into a scoped arena reclaimed in O(1).
5. **Lock it down with `@budget`:** Once a hot path hits zero allocations, add a `@budget(max_heap_allocs: 0, max_buffer_copies: 0)` test so it never silently regresses.

## Next Steps

See how Blood's CLI, JSON diagnostics, and offline `blood guide` / `blood map` power ultra-fast human and AI coding-agent workflows in [The Developer & AI Coding-Agent Inner Loop](03-ai-agent-inner-loop.md).
