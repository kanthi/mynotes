---
title: 'Chapter 13: Testing, Debugging and Tooling'
---

# Chapter 13: Testing, Debugging and Tooling

Fast code is useless if it silently produces wrong numbers or regresses on the next refactor. Mojo ships with a built-in test runner (`TestSuite`), microbenchmarking harness (`benchmark`), LLDB debugging support, and formatter so engineering discipline stays lightweight.

## Writing Tests with `TestSuite`

Place tests in `tests/test_*.mojo` and use Mojo's `testing` assertions (`assert_equal`, `assert_almost_equal`, `assert_raises`) together with `TestSuite.discover_tests`:

```mojo
from testing import TestSuite, assert_equal, assert_almost_equal, assert_raises

fn safe_div(a: Float64, b: Float64) raises -> Float64:
    if b == 0.0:
        raise Error("division by zero")
    return a / b

def test_safe_div_happy_path():
    assert_almost_equal(safe_div(10.0, 4.0), 2.5, atol=1e-9)

def test_safe_div_zero_raises():
    with assert_raises(contains="division by zero"):
        _ = safe_div(1.0, 0.0)

def main() raises:
    TestSuite.discover_tests[__functions_in_module()]().run()
```

Run your test suite from Pixi:

```bash
pixi run mojo test tests/
```

## Benchmarking Mojo Code

Never time a single loop iteration with `perf_counter_ns` alone—cold caches, CPU frequency scaling, and dead-code elimination distort results. Use Mojo's `benchmark` module with `benchmark.keep(...)` to prevent the compiler from optimizing away your result:

```mojo
import benchmark

fn sum_squares(n: Int) -> Int:
    var total = 0
    for i in range(n):
        total += i * i
    return total

def main():
    @parameter
    fn bench_fn():
        var res = sum_squares(100_000)
        benchmark.keep(res)

    var report = benchmark.run[bench_fn](min_runtime_secs=0.5, max_runtime_secs=2.0)
    report.print(benchmark.Unit.us)
```

Always compile benchmarks with `-O3` (`pixi run mojo build -O3 bench.mojo -o bench && ./bench`) so you measure realistic release performance.

## Debugging with LLDB and VS Code

Compile with full debug symbols (`-g -O0`) when stepping through complex ownership or pointer logic:

```bash
pixi run mojo build -g -O0 main.mojo -o main_debug
pixi run mojo debug ./main_debug
```

Inside the Mojo LLDB session, you can set breakpoints (`b main.mojo:42`), inspect local structs (`p my_struct`), print backtraces (`bt`), and step line-by-line (`n`, `s`). The VS Code Mojo extension wraps this workflow directly into graphical breakpoints and watch panels.

## Profiling Performance Bottlenecks

Follow a disciplined **measure → hypothesize → verify** loop:

1. **Macro profile first:** Capture a flamegraph with `perf record -g` (Linux) or Instruments Time Profiler (macOS) to find the top 1–2 functions consuming >80% of runtime.
2. **Check memory vs. compute bound:** High cache-miss rates mean fix data layout (SoA, tiling) before tuning arithmetic.
3. **GPU profiling:** Use NVIDIA Nsight Compute (`ncu`) or AMD `rocprof` on compiled Mojo binaries to inspect occupancy, warp stalls, and global memory coalescing.

## Development Workflow Best Practices

Define standard tasks in `pixi.toml` so every developer and CI runner executes identical commands:

```toml
[tasks]
fmt = "mojo format ."
test = "mojo test tests/"
bench = "mojo build -O3 benches/main.mojo -o /tmp/bench && /tmp/bench"
build = "mojo build -O3 src/main.mojo -o dist/app"
```

## Chapter Summary

- Use `TestSuite.discover_tests` and `mojo test` for fast unit and error-path tests.
- Measure performance with `benchmark.run` + `benchmark.keep` under `-O3` builds.
- Debug with `mojo build -g -O0` + `mojo debug` (LLDB) or VS Code breakpoints, and profile with `perf`, Instruments, or Nsight before optimizing.
