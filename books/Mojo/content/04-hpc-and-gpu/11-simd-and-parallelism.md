---
title: 'Chapter 11: SIMD, Parallelism and CPU Optimization'
---

# Chapter 11: SIMD, Parallelism and CPU Optimization

Modern CPUs are wide, parallel machines: a single core can execute 4 to 16 floating-point multiply-adds per clock cycle using **SIMD (Single Instruction, Multiple Data)** vector registers, and a workstation or server packs 8 to 128+ cores. Mojo makes both levels of parallelism first-class and portable.

![Two-Level CPU Scaling: parallelize x SIMD](../../images/diagram-mojo-simd-parallelize.svg)

## Understanding SIMD and Vectorization

Scalar code processes one number per instruction (`c[i] = a[i] + b[i]`). SIMD loads a contiguous vector of values (for example, eight 32-bit floats into a 256-bit AVX2 register or four into a 128-bit Apple NEON register) and executes one hardware instruction across all lanes simultaneously.

In C/C++, programmers either rely on fragile auto-vectorization hints or write non-portable architecture intrinsics (`_mm256_fmadd_ps`, `vfmaq_f32`). Mojo exposes SIMD as a portable built-in generic type.

## Using Mojo’s `SIMD` Types

`SIMD[dtype, width]` represents a fixed-size hardware vector whose width is a power of two. Query your CPU's optimal vector width at compile time with `simd_width_of[DType.float32]()`:

```mojo
from sys.info import simd_width_of
from algorithm import vectorize

fn saxpy_simd(
    a: Float32,
    x: UnsafePointer[Float32],
    y: UnsafePointer[Float32],
    out: UnsafePointer[Float32],
    n: Int,
):
    comptime W = simd_width_of[DType.float32]()

    @parameter
    fn compute[width: Int](i: Int):
        var xv = x.load[width=width](i)
        var yv = y.load[width=width](i)
        out.store[width=width](i, a * xv + yv)

    vectorize[compute, W](n)
```

Notice how `algorithm.vectorize` automatically processes the main body in wide `W`-lane chunks and cleanly handles any tail elements (`n % W`) at smaller power-of-two widths—zero manual remainder boilerplate.

## Multi-Core Parallelism with `parallelize`

Once a single core's SIMD pipelines are saturated, scale across CPU cores using `algorithm.parallelize`:

```mojo
from algorithm import parallelize, vectorize
from sys.info import num_performance_cores, simd_width_of

fn parallel_scale(data: UnsafePointer[Float32], n: Int, factor: Float32):
    var workers = num_performance_cores()
    var chunk = (n + workers - 1) // workers
    comptime W = simd_width_of[DType.float32]()

    @parameter
    fn worker(tid: Int):
        var start = tid * chunk
        var end = min(start + chunk, n)
        if start >= end:
            return

        @parameter
        fn vec_step[width: Int](offset: Int):
            var idx = start + offset
            data.store[width=width](idx, data.load[width=width](idx) * factor)

        vectorize[vec_step, W](end - start)

    parallelize[worker](workers)
```

Each worker writes a disjoint interval `[start, end)`. Two workers can still write different elements of the same cache line. This is called **false sharing**.

### Trace a boundary by hand

Take 34 Float32 elements, two workers and a buffer aligned to a 64-byte cache line. The chunk size is 17. Worker zero writes indices 0 through 16. Worker one writes 17 through 33. Indices 16 and 17 occupy bytes 64 and 68 at their starts, so both writes touch the second line. No index belongs to both workers.

Try a split at 16 instead. The ranges now contain 16 and 18 elements. The boundary is aligned, but the second worker has more work. Time both versions over repeated passes on a larger array before drawing a performance conclusion. A single shared boundary may be insignificant compared with the cost of launching workers.

### Check the tail before timing

For a vector width of eight, test lengths 0, 1, 7, 8, 9 and 17. Initialize element `i` to `i + 1`, multiply by two and compare every output with `2 * (i + 1)`. Missing a tail leaves an original value. Processing a boundary twice produces four times the original. Repeat with more workers than elements to exercise the empty-range guard.

## Performance Profiling on the CPU

Never optimize blind. Combine Mojo's built-in `benchmark` module with OS hardware-counter profilers:

- **Linux:** `perf stat -d ./app` (check IPC, L1/LLC cache misses, branch mispredictions) and `perf record -g ./app && perf report`.
- **macOS (Apple Silicon):** Xcode **Instruments** (Time Profiler + CPU Counters) or `sample`.
- **Assembly inspection:** `pixi run mojo build --emit asm main.mojo` lets you verify that your inner loop actually emitted fused vector instructions (`vfmadd231ps` on x86-64 or `fmla` on ARM64).

## Optimization Strategies for CPU Code

1. **Struct of Arrays (SoA) over Array of Structs (AoS):** Store `xs: List[Float32]` and `ys: List[Float32]` separately rather than `List[Point]` so SIMD loads grab contiguous floats without gather/scatter stalls.
2. **Cache tiling (blocking):** For matrix multiplication and convolutions, tile loops to fit inside L1 (32–64 KiB) and L2 (256 KiB–4 MiB) caches so memory bandwidth does not bottleneck your FMA units.
3. **Eliminate false sharing:** When parallel workers write per-thread accumulators, pad each worker's slot to 64 bytes (one cache line) or accumulate in a local register and write once at the end.
4. **Hoist allocations out of hot loops:** Reuse scratch buffers across iterations instead of calling `List` allocators inside a tight loop.

## Chapter Summary

- `SIMD[dtype, width]` and `simd_width_of[dtype]()` give portable vectorization across AVX2, AVX-512, and ARM NEON.
- `algorithm.vectorize` handles wide vector loops and tail remainders cleanly; `algorithm.parallelize` distributes chunks across physical cores.
- Pair SoA memory layouts, cache tiling, and hardware-counter profiling (`perf` / Instruments) to turn theoretical peak FLOPS into real throughput.
