---
title: '__launch_bounds__ and Register Pressure: What the Compiler Picks When You
  Say Nothing'
---

# __launch_bounds__ and Register Pressure: What the Compiler Picks When You Say Nothing

Every Streaming Multiprocessor (SM) on modern NVIDIA GPUs—Ampere (SM80), Ada Lovelace (SM89), Hopper (SM90), and Blackwell (SM100)—contains a fixed 256 KB register file partitioned into **65,536 32-bit registers**. Unlike CPU register files that use hardware register renaming over a small architectural set, GPU registers are statically allocated to resident warps for their entire lifetime. When a warp launches on an SM, its registers stay reserved until the warp exits, enabling zero-overhead context switching between warps.

That static partitioning creates a direct, unforgiving coupling between how many registers the compiler assigns to each thread and how many warps can reside on an SM simultaneously.

## How the Compiler Allocates Registers by Default

When you compile a CUDA kernel with `nvcc` and specify no launch bounds or register caps, `ptxas` (the PTX-to-SASS optimizing assembler) optimizes aggressively for single-thread instruction throughput rather than SM occupancy. Its default upper limit is the hardware per-thread architectural maximum: **255 32-bit registers per thread**.

To minimize instruction latency and hide pipeline stalls within a single warp, `ptxas` performs:
1. **Aggressive loop unrolling** (`#pragma unroll`), which turns loop-carried array accesses into scalar registers.
2. **Instruction scheduling / hoisting**, which loads operands early to cover memory latency, widening variable live ranges and increasing peak simultaneous register demand.
3. **Common subexpression elimination and scalarization**, which keeps intermediate address calculations and tile fragments live in registers rather than recomputing them.

On a compute-heavy kernel, `ptxas` will happily allocate 72, 96, or 128 registers per thread if doing so avoids a single extra instruction or local memory spill. The compiler has no knowledge of your grid dimensions or block size unless you tell it, so it assumes worst-case block size (up to 1024 threads) and optimizes for instruction-level parallelism (ILP) up to the hardware limit.

## The Occupancy-Register Equation and Allocation Granularity

An SM on SM80/SM89/SM90/SM100 supports up to 64 resident warps (2,048 threads) and 65,536 registers. However, registers are not allocated per thread; they are allocated **per warp** in discrete chunks. On Volta through Blackwell, the register allocation unit is **256 registers per warp** (equivalent to **8 registers per thread** across a 32-thread warp).

If `ptxas` reports that your kernel uses $R_{\text{used}}$ registers per thread, the hardware rounds that up to the next multiple of 8:

$$R_{\text{alloc}} = 8 \left\lceil \frac{R_{\text{used}}}{8} \right\rceil$$

The maximum number of resident warps per SM permitted by the register file alone is then:

$$W_{\text{max}} = \left\lfloor \frac{65536}{32 \cdot R_{\text{alloc}}} \right\rfloor = \left\lfloor \frac{2048}{R_{\text{alloc}}} \right\rfloor$$

Furthermore, warps are dispatched in whole thread blocks. If a block has $B$ threads ($W_B = \lceil B / 32 \rceil$ warps), the number of active blocks per SM is constrained by both the register budget and the SM's block/warp limits (typically 16–32 max blocks/SM and 64 max warps/SM, depending on architecture):

$$N_{\text{blocks/SM}} = \min\left(N_{\text{hw\_max\_blocks}}, \left\lfloor \frac{64}{W_B} \right\rfloor, \left\lfloor \frac{W_{\text{max}}}{W_B} \right\rfloor\right)$$

Because of warp rounding and block-level quantization, register usage exhibits sharp **occupancy cliffs**:

| Registers/Thread ($R_{\text{used}}$) | Rounded ($R_{\text{alloc}}$) | Max Warps/SM | Theoretical Max Occupancy | Blocks/SM ($B = 256$, 8 warps) |
| :--- | :--- | :--- | :--- | :--- |
| 1–32 | 32 | 64 | 100.0% | 8 |
| 33–40 | 40 | 51 (48 aligned) | 75.0% | 6 |
| 41–48 | 48 | 42 (40 aligned) | 62.5% | 5 |
| 49–64 | 64 | 32 | 50.0% | 4 |
| 65–72 | 72 | 28 (24 aligned) | 37.5% | 3 |
| 73–80 | 80 | 25 (24 aligned) | 37.5% | 3 |
| 81–96 | 96 | 21 (16 aligned) | 25.0% | 2 |
| 97–128 | 128 | 16 | 25.0% | 2 |
| 129–255 | 136–256 | 8–15 | 12.5% | 1 |

Crossing from **32 to 33 registers** drops maximum theoretical occupancy from 100% to 75%. Crossing from **64 to 65 registers** for a 256-thread block drops active blocks per SM from 4 to 3 (37.5% occupancy), and crossing **80 to 81** drops it to 2 blocks (25% occupancy).

> [!NOTE]
> The register file also has a **register allocation granularity per block** on some architectures (blocks allocate in multiples of 4 warps on SM80/SM90 in certain configurations, though the SM warp-level rounding of 256 registers/warp dominates). Always verify exact achieved occupancy with `nvcc -Xptxas -v` and `ncu`.

## Controlling the Budget with `__launch_bounds__`

To force the compiler to respect an occupancy target, annotate the kernel declaration with `__launch_bounds__`:

```cuda
__global__ void __launch_bounds__(maxThreadsPerBlock, minBlocksPerMultiprocessor)
my_kernel(const float* __restrict__ in, float* __restrict__ out, int n) {
    // ...
}
```

On Hopper (SM90) and Blackwell (SM100), CUDA also supports an optional third argument for thread block clusters:

```cuda
__global__ void __launch_bounds__(maxThreadsPerBlock, minBlocksPerMultiprocessor, maxBlocksPerCluster)
cluster_kernel(...) {
    // ...
}
```

The parameters have strict hardware contracts:
- `maxThreadsPerBlock`: The maximum block size (`blockDim.x * blockDim.y * blockDim.z`) you promise to launch. Launching a block larger than this value fails at runtime with `cudaErrorLaunchOutOfResources` (or invalid configuration).
- `minBlocksPerMultiprocessor` (optional, defaults to 1): The minimum number of blocks you want resident on each SM simultaneously.
- `maxBlocksPerCluster` (optional, SM90+): Maximum blocks in a cluster, allowing `ptxas` to factor cluster-level resource limits.

From these two numbers, `ptxas` computes a hard per-thread register ceiling:

$$R_{\text{budget}} = \text{round\_down\_to\_8}\left(\left\lfloor \frac{65536}{\text{minBlocksPerMultiprocessor} \times \text{maxThreadsPerBlock}} \right\rfloor\right)$$

For example, `__launch_bounds__(256, 4)` targets $256 \times 4 = 1024$ resident threads per SM:

$$R_{\text{budget}} = \left\lfloor \frac{65536}{1024} \right\rfloor = 64 \text{ registers/thread}$$

If you instead pass `__launch_bounds__(256, 6)` ($1536$ threads/SM), the budget tightens to $\lfloor 65536 / 1536 \rfloor = 42.67 \rightarrow 40$ registers/thread.

### How `__launch_bounds__` Differs from `-maxrregcount`

You can also cap registers globally at compile time with `nvcc -maxrregcount=64`. The difference is scope and maintainability:
- `-maxrregcount=N` applies to **every kernel in the translation unit**. A small utility kernel and a register-heavy Tensor Core GEMM in the same `.cu` file get the same cap, which usually cripples one of them.
- `__launch_bounds__` is **per-kernel** and lives directly in the source code next to the algorithm whose register footprint it constrains. When both are specified, `ptxas` uses the stricter of the two limits if `-maxrregcount` is lower, though `__launch_bounds__` is the standard pattern in production libraries (CUTLASS, FlashAttention, vLLM).

## What Happens When `ptxas` Runs Out of Registers: Spilling

When the live variable demand exceeds $R_{\text{budget}}$, `ptxas` first tries **rematerialization** (recomputing cheap values like address offsets instead of keeping them in registers) and **tighter instruction scheduling** (delaying loads until immediately before use).

If that is insufficient, the compiler **spills** registers to **local memory** (`LDL` / `STL` instructions in SASS).

> [!WARNING]
> Despite its name, CUDA "local memory" is **not** fast on-chip SRAM. It resides in off-chip HBM/GDDR alongside global memory, organized in a per-thread interleaved layout so warp-wide spills coalesce. Spill stores and loads pass through the L1/L2 cache hierarchy, consuming L1/L2 bandwidth, MSHR slots, and potentially HBM bandwidth if evicted from cache.

Let's inspect a concrete example. Consider a kernel that maintains a 16-element thread-local accumulator array while performing non-trivial indexing and transcendental math:

```cuda
#include <cuda_runtime.h>
#include <math.h>

template <int THREADS, int MIN_BLOCKS>
__global__ void
#if defined(USE_BOUNDS)
__launch_bounds__(THREADS, MIN_BLOCKS)
#endif
heavy_accumulator_kernel(const float* __restrict__ x,
                         float* __restrict__ out,
                         int n) {
    int tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= n) return;

    float acc[16];
    #pragma unroll
    for (int i = 0; i < 16; ++i) {
        acc[i] = x[tid + i * n];
    }

    #pragma unroll
    for (int step = 0; step < 8; ++step) {
        #pragma unroll
        for (int i = 0; i < 16; ++i) {
            float v = acc[i];
            acc[i] = fmaf(v, 0.99f, sinf(v * 0.1f + (float)step));
        }
    }

    float sum = 0.0f;
    #pragma unroll
    for (int i = 0; i < 16; ++i) {
        sum += acc[i];
    }
    out[tid] = sum;
}

template __global__ void heavy_accumulator_kernel<256, 4>(const float*, float*, int);
```

Compile with `-Xptxas -v` for SM90 (Hopper) across three configurations:

```bash
# 1. No launch bounds (compiler chooses freely)
nvcc -arch=sm_90 -O3 -Xptxas -v -c kernel.cu -o none.o

# 2. Moderate launch bounds: 256 threads, 4 blocks/SM -> 64 regs/thread budget
nvcc -arch=sm_90 -O3 -DUSE_BOUNDS -Xptxas -v -c kernel.cu -o bounds_64.o

# 3. Over-constrained: change template to <256, 8> -> 32 regs/thread budget
nvcc -arch=sm_90 -O3 -DUSE_BOUNDS -Xptxas -v -c kernel_tight.cu -o bounds_32.o
```

Typical `ptxas` diagnostic output looks like this:

```text
# 1. Unconstrained:
ptxas info    : Used 44 registers, used 0 barriers, 400 bytes cmem[0]

# 2. __launch_bounds__(256, 4) -> budget 64 regs:
ptxas info    : Used 44 registers, used 0 barriers, 400 bytes cmem[0]

# 3. __launch_bounds__(256, 8) -> budget 32 regs (forces spills!):
ptxas info    : Used 32 registers, used 0 barriers, 64 bytes stack frame, 128 bytes spill stores, 144 bytes spill loads
```

In case 3, forcing 100% occupancy (8 blocks of 256 threads) leaves only 32 registers per thread, which cannot hold `acc[16]` plus loop temporaries simultaneously. The compiler emits `64 bytes stack frame, 128 bytes spill stores, 144 bytes spill loads`—every iteration now writes and reads local memory through L1.

## When High Register Pressure Is Intentional

High occupancy is **not** universally optimal. Two distinct kernel classes behave oppositely under register pressure:

1. **Memory-bandwidth-bound kernels** (elementwise ops, reductions, RMSNorm, LayerNorm, small-batch decode):
   - These kernels do few FLOPs per byte loaded from HBM.
   - To saturate HBM bandwidth (e.g., 3.35 TB/s on H100 SXM or 8 TB/s on B200), the SM needs enough in-flight memory requests to cover the ~400–600 cycle HBM latency (Little's Law).
   - Running at 50%–100% occupancy (32–64 registers/thread) provides plenty of warps to keep memory pipelines full.

2. **Compute-bound / Tensor Core kernels** (large GEMM, FlashAttention prefill):
   - A 128×128 output tile in a warp-tiled GEMM or FlashAttention kernel requires holding large $C$ / $O$ accumulator fragments in registers across the entire $K$-loop.
   - A single warp executing `wgmma.mma_async` on Hopper or `tcgen05.mma` on Blackwell may legitimately need **168 to 240 registers per thread**, running at **12.5% to 25% occupancy** (1–2 blocks per SM).
   - Forcing lower register usage here causes catastrophic spilling or forces smaller register tiles, reducing arithmetic intensity and starving the Tensor Cores.

### Dynamic Register Reallocation on Hopper and Blackwell (`setmaxnreg`)

Starting with Hopper (SM90), NVIDIA introduced **warp-group-level dynamic register reallocation** via the PTX instructions `setmaxnreg.inc.sync.aligned.u32` and `setmaxnreg.dec.sync.aligned.u32`.

In **warp-specialized** kernels (such as FlashAttention-3 and CUTLASS 3.x/4.x GEMMs):
- **Producer warps** only issue TMA (`cp.async.bulk.tensor`) loads and barrier arrivals; they need very few registers (e.g., 24–40 registers/thread).
- **Consumer warps** execute Tensor Core `wgmma` instructions and softmax/epilogue math; they need massive register files (e.g., 216–240 registers/thread).

Without dynamic reallocation, all warps in the block would reserve the maximum register count, wasting register file capacity on idle producer registers. Using `setmaxnreg.dec` on producer warps and `setmaxnreg.inc` on consumer warps lets the block redistribute its 65,536-register pool unevenly across warps—achieving both high Tensor Core tile sizes and overlapping TMA pipelines without spilling.

## Practical Workflow for Tuning Register Pressure

1. **Always compile with `-Xptxas -v`** (or `-lineinfo -Xptxas -v`) during kernel development so register counts and spill bytes are visible on every build.
2. **Check occupancy cliffs, not raw register numbers**: Dropping from 40 to 36 registers changes nothing (both round to 40); dropping from 41 to 40 unlocks an extra warp/block slot.
3. **Never tolerate unexpected spills**: Any non-zero `spill stores` or `spill loads` in a hot loop warrants checking whether `#pragma unroll` was too aggressive or `__launch_bounds__` was set too tight.
4. **Profile with Nsight Compute** (see [Nsight Compute Basics for Kernel Authors](01d-nsight-compute-basics.md)) to verify whether `smsp__pcsamp_warps_issue_stalled_long_scoreboard` (needs more warps/occupancy) or `l1tex__data_pipe_lsu_wavefronts_mem_local` (spilling) is actually limiting throughput.
