---
title: Occupancy and Latency Hiding
---
# Occupancy and Latency Hiding

GPUs do not rely on large caches or speculative out-of-order windows to hide latency. Instead, a Streaming Multiprocessor (SM) keeps dozens of warps resident simultaneously and switches between ready warps with zero context-switch penalty whenever the active warp stalls on a memory fetch or arithmetic dependency. **Occupancy** measures how full those hardware warp slots are—and understanding when occupancy helps versus when it hurts is critical for kernel tuning.

## Latency Hiding and Little's Law

By Little's Law, the amount of concurrent in-flight work required to keep a pipeline saturated equals the product of issue bandwidth and latency:

$$N_{\text{in-flight}} = \text{Issue Rate} \times L$$

Consider an NVIDIA H100 (SM90) SM with 4 warp schedulers, where each scheduler can issue 1 instruction per cycle:

- **Arithmetic pipeline** ($L_{\text{math}} \approx 4$ cycles for FP32 FMA): Each scheduler needs at least $4$ independent instructions in flight—either $4$ warps issuing 1 instruction each, or $1$ warp issuing $4$ independent instructions (ILP).
- **HBM3 memory pipeline** ($L_{\text{mem}} \approx 450$ cycles): To hide global memory latency without stalling, each SM needs roughly $4 \times 450 = 1{,}800$ independent operations in flight across its warps—unless each thread issues multiple independent memory loads before consuming the results.

## Theoretical vs. Achieved Occupancy

**Theoretical occupancy** is the ratio of active warps an SM can host for a given kernel configuration to the hardware maximum:

$$\text{Theoretical Occupancy} = \frac{\text{Active Warps per SM}}{\text{Max Warps per SM}}$$

**Achieved occupancy** is the runtime average measured by hardware performance counters (`sm__warps_active.avg.pct_of_peak_sustained_active`), which can be lower than theoretical occupancy due to tail effects (uneven final wave of blocks) or warp divergence/early exits.

### The Four Hardware Resource Limiters

On Hopper (SM90) and Ampere (SM80), each SM has fixed physical budgets:

| Resource | Ampere (SM80) | Hopper (SM90) | Ada (SM89) |
| :--- | :--- | :--- | :--- |
| Max Warps / SM | $64$ ($2{,}048$ threads) | $64$ ($2{,}048$ threads) | $48$ ($1{,}536$ threads) |
| Max Thread Blocks / SM | $32$ | $32$ | $24$ |
| 32-bit Registers / SM | $65{,}536$ | $65{,}536$ | $65{,}536$ |
| Max Registers / Thread | $255$ | $255$ | $255$ |
| Max Shared Memory / SM | $164\text{ KiB}$ | $228\text{ KiB}$ | $100\text{ KiB}$ |

Resident blocks per SM is constrained by the **tightest** of four limits:

1. **Thread block size & max blocks/SM**:
   - A block of $32$ threads ($1$ warp) hits the $32$-block/SM ceiling at $32 \times 1 = 32$ warps $\implies \mathbf{50\%}$ max occupancy.
   - A block of $768$ threads ($24$ warps) fits only $\lfloor 64 / 24 \rfloor = 2$ blocks/SM $= 48$ warps $\implies \mathbf{75\%}$ max occupancy.
   - Block sizes of $128$, $256$, or $512$ divide $2{,}048$ evenly and allow $100\%$ occupancy from thread count alone.

2. **Registers per thread**:
   Registers are allocated in hardware chunks (typically 256 registers per warp on SM80/SM90, i.e., granularity of 8 registers/thread). If a kernel uses $68$ registers/thread, the compiler/hardware rounds up or allocates $72$ registers/thread ($2{,}304$ registers/warp). On an SM with $65{,}536$ registers:
   $$\text{Max Warps} = \left\lfloor \frac{65{,}536}{2{,}304} \right\rfloor = 28\text{ warps} \implies \text{aligned to block size}$$
   If `blockDim.x = 256` ($8$ warps/block), only $\lfloor 28 / 8 \rfloor = 3$ blocks fit ($24$ warps $= 37.5\%$ occupancy). Crossing a register cliff by even 1 register can drop occupancy by a full block!

3. **Shared memory per block**:
   If a kernel requests $96\text{ KiB}$ of dynamic shared memory per block on an H100 ($228\text{ KiB}$/SM), at most $\lfloor 228 / 96 \rfloor = 2$ blocks can run concurrently per SM.

4. **Barrier / cluster limits**:
   On SM90+, cluster sizes must divide cleanly into available SMs within a GPC.

## Inspecting Resource Usage and Controlling Cliffs

You can inspect exact per-kernel register and shared-memory usage at compile time with `--ptxas-options=-v` (or `-Xptxas -v`):

```bash
nvcc -O3 -arch=sm_90 --ptxas-options=-v kernel.cu -o kernel
```

Example compiler output:

```text
ptxas info    : Compiling entry function '_Z14gemm_tile_kern...' for 'sm_90'
ptxas info    : Function properties for _Z14gemm_tile_kern...
    0 bytes stack frame, 0 bytes spill stores, 0 bytes spill loads
ptxas info    : Used 64 registers, used 32768 bytes smem, 384 bytes cmem[0]
```

If `spill stores` or `spill loads` is nonzero, the kernel exceeded its register budget and is spilling registers into **Local Memory**—which physically resides in global DRAM (cached in L1/L2).

To guide the compiler's register allocation explicitly, use `__launch_bounds__(maxThreadsPerBlock, minBlocksPerMultiprocessor)`:

```cpp
__global__ void __launch_bounds__(256, 4)
tuned_kernel(int n, const float* __restrict__ a, float* __restrict__ b) {
    // Compiler targets <= 64 registers/thread so 4 blocks of 256 threads
    // (1024 threads = 50% occupancy) fit in 65,536 registers/SM.
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        b[idx] = a[idx] * 2.0f + 1.0f;
    }
}
```

> [!CAUTION]
> Forcing high occupancy by aggressively capping registers with `-maxrregcount=32` or a high `minBlocksPerMultiprocessor` frequently degrades performance: the compiler spills live variables to local memory, trading fast register reads for high-latency L1/L2/DRAM traffic.

## Why 100% Occupancy Is Rarely Optimal

A pervasive misconception is that higher occupancy always produces faster kernels. In practice, **25% to 50% occupancy** often outperforms 100% occupancy for compute- and bandwidth-intensive kernels alike:

- **Instruction-Level Parallelism (ILP) substitutes for warps**: If each thread computes 4 independent outputs (`float4` vectorized loads or $4 \times 4$ register tiling), each warp provides $4\times$ more independent operations in flight, satisfying Little's Law at $25\%$ occupancy.
- **Data reuse requires registers and shared memory**: High-performance GEMM and FlashAttention kernels intentionally consume 128–255 registers per thread and $> 100\text{ KiB}$ of shared memory per block to hold large accumulator tiles and multi-stage asynchronous memory pipelines. Running 1 or 2 large blocks per SM maximizes arithmetic intensity and minimizes HBM traffic, which dominates wall-clock time far more than extra resident warps.

### Diagnostic Decision Tree

When profiling a kernel in Nsight Compute (`ncu`), pair occupancy with warp stall reasons (`smsp__average_warps_issue_stalled_*`):

1. **Low occupancy + high `stall_long_scoreboard`** (waiting on HBM/global loads): Increase occupancy (reduce block SMEM or register count) *or* increase per-thread ILP (`float4` / unrolled independent loads) to cover memory latency.
2. **Low occupancy + high `stall_math_pipe_throttle` or Tensor Core pipe at $> 85\%$**: The kernel is already compute-saturated; raising occupancy will yield zero speedup.
3. **High occupancy + high `stall_barrier`** (`__syncthreads()`): Blocks are too large or work per thread is imbalanced; try smaller block sizes (e.g., 128 or 256 instead of 1024) or warp-specialized producer/consumer patterns.
4. **High occupancy + low DRAM & compute utilization + high `spill_loads`**: Register spilling is saturating L1/L2; relax `__launch_bounds__` to give each thread more registers, accepting lower occupancy for zero spills.
