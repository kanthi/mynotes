---
title: Parallelism on the CPU
---
# Parallelism on the CPU

Modern CPUs are latency-optimized machines designed to make a single instruction stream run as fast as possible while supporting dozens to hundreds of concurrent hardware threads. Understanding where CPU parallelism comes from—and where it hits physical limits—provides the foundation for reasoning about GPU architectures and kernel design.

## The Four Axes of CPU Parallelism

A single CPU core executes instructions across four distinct hardware mechanisms:

1. **Instruction-Level Parallelism (ILP)**: Out-of-order (OoO) execution engines decode multiple instructions per cycle (typically 4 to 8 wide), rename architectural registers onto a larger physical register file (hundreds of entries), and dispatch independent operations to parallel execution ports within a Reorder Buffer (ROB).
2. **Data-Level Parallelism (SIMD)**: Vector units execute a single instruction across multiple packed data lanes simultaneously—256-bit (8 `float`s) in AVX2, 512-bit (16 `float`s) in AVX-512, or scalable vectors in ARM SVE/SME.
3. **Simultaneous Multithreading (SMT)**: A physical core presents two (or more) architectural thread contexts sharing the same execution ports, caches, and branch predictors, allowing one thread to use idle ports while the other stalls on a cache miss.
4. **Thread-Level Parallelism (TLP)**: Multiple physical cores, often organized into Core Complex Dies (CCDs) or Non-Uniform Memory Access (NUMA) sockets, execute independent instruction streams concurrently.

```text
+-------------------------------------------------------------------------+
| CPU Socket (e.g., 64 Cores, 2 NUMA Nodes)                               |
|  +-------------------------------+   +-------------------------------+  |
|  | Core 0 (SMT: 2 HW Threads)    |   | Core 1 (SMT: 2 HW Threads)    |  |
|  |  +-----------+ +-----------+  |   |  +-----------+ +-----------+  |  |
|  |  | Scalar    | | 512-bit   |  |   |  | Scalar    | | 512-bit   |  |  |
|  |  | ALU/AGU   | | SIMD FMA  |  |   |  | ALU/AGU   | | SIMD FMA  |  |  |
|  |  +-----------+ +-----------+  |   |  +-----------+ +-----------+  |  |
|  |  L1d (48 KiB) | L1i (32 KiB)  |   |  L1d (48 KiB) | L1i (32 KiB)  |  |
|  |  L2 Cache (1-2 MiB private)   |   |  L2 Cache (1-2 MiB private)   |  |
|  +---------------+---------------+   +---------------+---------------+  |
|                  |                                   |                  |
|                  +-----------------+-----------------+                  |
|                                    |                                    |
|                  Shared Last-Level Cache (L3, 64-256 MiB)               |
|                                    |                                    |
|                  DDR5 Memory Controllers (e.g., 8-12 channels)          |
+-------------------------------------------------------------------------+
```

Because each core dedicates vast silicon area and power to branch predictors, speculative execution, large reorder buffers, and multi-megabyte coherent caches, a high-end server CPU typically delivers $2\text{–}6\text{ TFLOP/s}$ of FP32 compute, compared to $67\text{ TFLOP/s}$ FP32 (and nearly $1{,}000\text{ TFLOP/s}$ BF16 Tensor Core) on a contemporary data-center GPU.

## Memory Hierarchy, Cache Lines, and Latency

DRAM latency has improved far more slowly than processor clock speeds. A modern CPU core running at $3.5\text{ GHz}$ has a clock period of $0.286\text{ ns}$, whereas a round-trip to main memory takes roughly $80\text{–}100\text{ ns}$—equivalent to $280\text{–}350$ clock cycles.

| Level | Typical Capacity | Access Latency | Bandwidth Scope |
| :--- | :--- | :--- | :--- |
| Registers | Few KiB (physical file) | $0\text{–}1$ cycle | Per-core execution ports |
| L1 Data Cache (L1d) | $32\text{–}48\text{ KiB}$ / core | $4\text{–}5$ cycles ($\sim 1.3\text{ ns}$) | $\sim 200\text{–}400\text{ GB/s}$ / core |
| L2 Cache | $1\text{–}2\text{ MiB}$ / core | $12\text{–}15$ cycles ($\sim 4\text{ ns}$) | $\sim 100\text{–}200\text{ GB/s}$ / core |
| L3 Cache (LLC) | $2\text{–}4\text{ MiB}$ / core (shared) | $40\text{–}70$ cycles ($\sim 15\text{ ns}$) | Ring / mesh interconnect |
| Main Memory (DDR5) | $64\text{ GiB}\text{–}2\text{ TiB}$ | $280\text{–}350$ cycles ($\sim 90\text{ ns}$) | $300\text{–}500\text{ GB/s}$ / socket |

Memory is transferred between DRAM and caches in fixed **64-byte cache lines** (16 single-precision `float`s). If a kernel reads a single 4-byte `float` at stride $64\text{ bytes}$, the hardware still fetches all 64 bytes, wasting $93.75\%$ of memory bandwidth and cache capacity.

### Hardware Prefetching and Spatial Locality

CPU cores include stride and stream prefetchers that detect sequential or constant-stride access patterns within a 4 KiB virtual page and issue speculative loads ahead of the instruction stream. Pointer-chasing structures (linked lists, unbalanced trees) defeat hardware prefetchers because the address of load $k+1$ depends on the data returned by load $k$.

## SIMD Vectorization in Practice

Consider a fused multiply-add (FMA) loop: $y_i = a x_i + y_i$ (`saxpy`). On a core with two 512-bit FMA execution units running at $3.0\text{ GHz}$:

- **Scalar execution**: 1 FMA per cycle (or 2 if unrolled without dependencies) $\implies 6\text{ GFLOP/s}$ per core.
- **AVX-512 execution**: 16 `float`s per vector $\times$ 2 FMAs/op $\times$ 2 ports/cycle $\times$ $3.0\text{ GHz} = 192\text{ GFLOP/s}$ per core.

In practice, `saxpy` is bottlenecked by DRAM bandwidth long before reaching $192\text{ GFLOP/s}$, whereas compute-dense kernels operating out of L1/L2 (such as small matrix multiplications) require explicit vectorization to saturate the execution ports.

### Explicit AVX-512 Intrinsics vs. Auto-Vectorization

Compilers (`gcc -O3 -march=native`, `clang -O3 -march=native`) auto-vectorize simple loops, but bail out whenever pointer aliasing, loop-carried dependencies, or non-contiguous control flow prevent proving equivalence. Using `__restrict__` promises the compiler that pointers do not overlap:

```cpp
#include <immintrin.h>
#include <cstddef>

void saxpy_scalar_hint(std::size_t n, float a,
                       const float* __restrict__ x,
                       float* __restrict__ y) {
    for (std::size_t i = 0; i < n; ++i) {
        y[i] = a * x[i] + y[i];
    }
}

void saxpy_avx512(std::size_t n, float a,
                  const float* __restrict__ x,
                  float* __restrict__ y) {
    const __m512 va = _mm512_set1_ps(a);
    std::size_t i = 0;
    for (; i + 16 <= n; i += 16) {
        __m512 vx = _mm512_loadu_ps(x + i);
        __m512 vy = _mm512_loadu_ps(y + i);
        __m512 vres = _mm512_fmadd_ps(va, vx, vy);
        _mm512_storeu_ps(y + i, vres);
    }
    for (; i < n; ++i) {
        y[i] = a * x[i] + y[i];
    }
}
```

> [!NOTE]
> Unaligned loads (`_mm512_loadu_ps`) incur zero penalty on modern x86 cores when the accessed memory does not cross a 64-byte cache-line boundary, and minimal penalty otherwise. Aligning buffers to 64 bytes (`std::aligned_alloc(64, bytes)`) eliminates split-line loads altogether.

## Multi-Threading, Scaling Laws, and Coherence Traps

Scaling across $P$ cores is governed by two complementary laws depending on whether problem size is fixed or grows with compute capacity.

Let $f \in [0, 1]$ be the parallelizable fraction of execution time on a single core, and $(1 - f)$ the strictly serial fraction (synchronization, I/O, kernel launch overhead).

- **Amdahl's Law (Fixed Problem Size)**:
  $$S_{\text{Amdahl}}(P) = \frac{1}{(1 - f) + \frac{f}{P}}$$
  Even if $f = 0.98$, an infinitely parallel machine ($P \to \infty$) achieves at most $S = 1 / 0.02 = 50\times$.

- **Gustafson's Law (Scaled Problem Size)**:
  If the serial fraction $(1 - f)$ stays constant while the parallel workload scales linearly with $P$:
  $$S_{\text{Gustafson}}(P) = (1 - f) + P \cdot f$$

### False Sharing

CPU caches maintain coherence across cores via protocols such as MESI/MOESI at the granularity of a **64-byte cache line**. When two cores modify different variables that happen to reside on the same 64-byte cache line, the coherence controller invalidates the line in the remote core's L1/L2 cache on every write, forcing expensive cross-core ownership transfers.

```cpp
#include <atomic>
#include <cstddef>
#include <new>
#include <thread>
#include <vector>

// Bad: adjacent counters share a single 64-byte cache line.
struct PackedCounter {
    std::atomic<std::size_t> value{0};
};

// Good: each counter occupies its own cache line.
struct alignas(64) PaddedCounter {
    std::atomic<std::size_t> value{0};
};
```

> [!WARNING]
> Standard mutexes or `std::atomic` counters packed into a contiguous array are the most common cause of negative multi-threaded scaling on CPUs. Pad per-thread accumulators to `std::hardware_destructive_interference_size` (64 bytes on x86-64) or accumulate into thread-local registers and reduce once at the end.

### NUMA Topology and First-Touch Allocation

On multi-socket servers or chiplet CPUs configured in Sub-NUMA Clustering (SNC) / NPS4 mode, accessing DRAM attached to a remote socket traverses an inter-socket interconnect (UPI/Infinity Fabric), roughly doubling latency and cutting available bandwidth. Linux allocates physical pages on the NUMA node of the thread that **first writes** to each 4 KiB page (*first-touch policy*), not the thread that calls `malloc` or `new`.

```cpp
#include <omp.h>
#include <vector>

void numa_aware_init(float* x, float* y, std::size_t n) {
    // Initialize in parallel with the same schedule used by compute kernels
    // so each core's local NUMA domain backs its slice of the arrays.
    #pragma omp parallel for schedule(static)
    for (std::size_t i = 0; i < n; ++i) {
        x[i] = 1.0f;
        y[i] = 2.0f;
    }
}
```

When running OpenMP or thread-pool workloads on NUMA systems, pinning threads with `OMP_PROC_BIND=close` and `OMP_PLACES=cores` prevents the OS scheduler from migrating threads away from their locally touched pages.

## Why CPUs Hit a Throughput Wall

Suppose we want to multiply two $4096 \times 4096$ FP32 matrices ($2 \times 4096^3 \approx 1.37 \times 10^{11}$ FLOPs). Even a 64-core CPU delivering $4\text{ TFLOP/s}$ sustained FP32 takes $\sim 34\text{ ms}$, while an H100 SXM5 GPU delivers $67\text{ TFLOP/s}$ FP32 ($\sim 2\text{ ms}$) or $989\text{ TFLOP/s}$ BF16 Tensor Core ($\sim 0.14\text{ ms}$).

The gap is structural:

- CPUs spend transistors on single-thread latency reduction (large caches, deep OoO windows, branch prediction).
- GPUs invert this trade-off: they replace large per-core caches and speculative hardware with thousands of lightweight execution lanes, massive register files, and high-bandwidth HBM3/HBM3e memory interfaces, relying on **massive thread concurrency** rather than caches to hide memory latency.

Before writing GPU code, however, you need a quantitative framework to know whether a kernel is limited by arithmetic throughput or memory bandwidth—the subject of [Roofline Lab: Predict Then Measure](02-roofline-model-and-limits.md).
