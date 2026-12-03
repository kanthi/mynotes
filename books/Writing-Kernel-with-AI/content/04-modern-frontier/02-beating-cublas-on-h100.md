---
title: Beating cuBLAS on an H100
---

# Beating cuBLAS on an H100

An NVIDIA H100 SXM5 delivers **989 TFLOPS** of dense FP16/BF16 Tensor Core compute and **3.35 TB/s** of HBM3 bandwidth across 132 Streaming Multiprocessors (SMs). At a ridge point of $\approx 295\text{ FLOP/byte}$, a $4096 \times 4096 \times 4096$ GEMM has arithmetic intensity $I \approx 1365\text{ FLOP/byte}$—squarely compute-bound. Yet a naive Ampere-style `cp.async` + `HMMA` kernel ported to an H100 stalls around 300–450 TFLOPS, less than half of cuBLAS.

Reaching—and on fused or non-square shapes, beating—cuBLAS on `sm_90a` requires replacing thread-cooperative loads and warp-level `HMMA` with Hopper's asynchronous hardware architecture: **TMA**, **WGMMA**, **dynamic register reallocation**, and **warp-specialized persistent scheduling**.

![Hopper H100 warp-specialized TMA and WGMMA pipeline showing Producer Warps issuing asynchronous TMA copies into a swizzled SMEM ring buffer consumed by 128-thread Consumer Warp Groups](../../images/diagram-hopper-tma-warp-spec.svg)

## Hopper Hardware Primitives

### Tensor Memory Accelerator (TMA)

In Ampere (`sm_80`), every thread in a CTA computes pointer offsets, bounds checks, and issues `cp.async` instructions. On Hopper (`sm_90a`), the **TMA** unit is dedicated hardware per SM that executes multidimensional tensor copies asynchronously from **a single thread** (`elect.sync`):

- **Host-side `CUtensorMap`**: Encodes base pointer, tensor dimensions, strides, box (tile) dimensions, and shared-memory swizzle mode (`CU_TENSOR_MAP_SWIZZLE_128B`).
- **Hardware bounds-checking**: Out-of-bounds elements are zero-filled automatically by hardware, eliminating predicated tail-check branches.
- **TMA Multicast**: Within a Thread Block Cluster (e.g., `2x1` or `1x2` CTAs), a single TMA load fetches data from HBM once and broadcasts it across the distributed shared memory of multiple CTAs, cutting HBM traffic by $2\times$ for shared $A$ or $B$ tiles.
- **`mbarrier` transaction tracking**: Instead of counting threads, TMA decrements a byte counter initialized by `mbarrier.arrive.expect_tx` and flips the barrier phase bit when all bytes arrive in SMEM.

### Warp Group MMA (`WGMMA`)

Hopper introduces **Warp Groups**: 4 contiguous warps (128 threads) acting as a single execution unit. The `wgmma.mma_async` instruction executes shapes such as `m64n256k16` (FP16/BF16 with FP32 accumulation) across all 128 threads simultaneously:

- **Operand $B$** is read directly from a **128-byte swizzled SMEM descriptor** without first staging into registers, saving both `LDS` instructions and register file capacity.
- **Operand $A$** can be sourced either from SMEM (`SS` mode) or registers (`RS` mode).
- **Accumulator $D$** stays distributed across the 128 threads' register files (`RMEM`)—for `m64n256k16`, each thread holds $64 \times 256 / 128 = 128$ `fp32` accumulators.

### Dynamic Register Allocation (`setmaxnreg`)

Each Hopper SM has 65,536 32-bit registers (256 KB). In a traditional kernel, every thread in a CTA receives the same static register budget. With warp specialization, the **Producer Warp Group** only issues TMA descriptors and manages barriers, needing $\le 40$ registers/thread, while two **Consumer Warp Groups** each need $> 200$ registers/thread for `WGMMA` accumulators.

Hopper's `setmaxnreg` PTX instruction dynamically redistributes registers at runtime:

```cpp
// Producer warp group (128 threads) sheds registers down to 40
if (warp_group_idx == 0) {
    asm volatile("setmaxnreg.dec.sync.aligned.u32 %0;\n" :: "n"(40));
    run_producer_tma_loop(...);
} else {
    // Two consumer warp groups (256 threads) claim 232 registers each:
    // 128 * 40 + 256 * 232 = 64,512 <= 65,536 total SM registers!
    asm volatile("setmaxnreg.inc.sync.aligned.u32 %0;\n" :: "n"(232));
    run_consumer_wgmma_loop(...);
}
```

## Warp-Specialized Persistent GEMM Architecture

To keep Tensor Cores saturated across tile boundaries without grid-launch tails or wave quantization, structure the kernel as a **persistent CTA grid**:

1. **Grid size**: Launch exactly `num_SMs` CTAs (132 on H100 SXM5, or a multiple of the cluster size). Each CTA loops over output tiles $(m, n)$ pulled from a deterministic L2-swizzled scheduler.
2. **SMEM Ring Buffer**: Partition the 228 KB shared memory into $S$ pipeline stages (typically $S = 4\text{--}7$, depending on tile size, e.g., $128 \times 256 \times 64$ in `fp16` $\approx 48\text{ KB/stage}$). Each stage $s$ holds $A_s$, $B_s$, and two `mbarrier` objects: `full_barrier[s]` and `empty_barrier[s]`.
3. **Producer Loop**:
   - Wait on `empty_barrier[s]` using the current phase bit `phase_empty`.
   - Single elected thread issues `cp.async.bulk.tensor` for $A_s$ and $B_s$ and calls `mbarrier.arrive.expect_tx` with `sizeof(A_tile) + sizeof(B_tile)`.
4. **Consumer Loop**:
   - Wait on `full_barrier[s]` with `phase_full`.
   - Issue `warpgroup_arrive()`, unroll `wgmma.mma_async` across $k$-subtiles, issue `warpgroup_commit_batch()`, and call `warpgroup_wait<0>()` (or `<1>` to overlap epilogue/next-stage).
   - Arrive on `empty_barrier[s]` to release the SMEM slot back to the producer.
5. **TMA Store Epilogue**: Instead of writing accumulators directly to HBM from registers (`STG`), consumers write to a dedicated SMEM epilogue buffer (`STS.128` with swizzling) and a single thread issues `cp.async.bulk.tensor` (SMEM $\to$ GMEM), allowing the next $K$-loop tile to start immediately.

### L2-Swizzled Persistent Tile Scheduling

Naive row-major tile assignment causes CTAs running concurrently across 132 SMs to stream distinct rows of $A$ and all columns of $B$, thrashing the 50 MB L2 cache. Grouping tiles into $G$-wide vertical swizzles (e.g., $G = 8$) ensures concurrent CTAs reuse the same $A$ and $B$ slices in L2:

```cpp
__device__ __forceinline__ void get_swizzled_tile(
    int linear_idx, int M_tiles, int N_tiles, int group_size,
    int& tile_m, int& tile_n)
{
    int tiles_per_group = group_size * N_tiles;
    int group_id = linear_idx / tiles_per_group;
    int first_m = group_id * group_size;
    int m_in_group = min(group_size, M_tiles - first_m);
    int idx_in_group = linear_idx % tiles_per_group;

    tile_m = first_m + (idx_in_group % m_in_group);
    tile_n = idx_in_group / m_in_group;
}
```

### Core `mbarrier` + `WGMMA` Synchronization Loop

The inner synchronization pattern in CUDA/PTX between producer and consumer warp groups looks like this:

```cpp
// Consumer waiting on stage s and issuing WGMMA
uint32_t smem_bar_addr = __cvta_generic_to_shared(&full_barrier[s]);
asm volatile(
    "{\n"
    "  .reg .pred P1;\n"
    "  LAB_WAIT:\n"
    "  mbarrier.try_wait.parity.shared::cta.b64 P1, [%0], %1;\n"
    "  @!P1 bra LAB_WAIT;\n"
    "}\n"
    :: "r"(smem_bar_addr), "r"(phase_full)
);

// Fence register/SMEM visibility before WGMMA reads SMEM descriptors
asm volatile("wgmma.fence.sync.aligned;\n" ::: "memory");

#pragma unroll
for (int k_step = 0; k_step < TILE_K / 16; ++k_step) {
    // Issue asynchronous m64n256k16 WGMMA from SMEM descriptors desc_a, desc_b
    wgmma_m64n256k16_f32_f16_ss(acc, desc_a + k_step * step_a, desc_b + k_step * step_b);
}

asm volatile("wgmma.commit_group.sync.aligned;\n" ::: "memory");
asm volatile("wgmma.wait_group.sync.aligned 0;\n" ::: "memory");

// Signal producer that stage s is free
if (threadIdx.x % 128 == 0) {
    uint32_t empty_addr = __cvta_generic_to_shared(&empty_barrier[s]);
    asm volatile("mbarrier.arrive.shared::cta.b64 _, [%0];\n" :: "r"(empty_addr));
}
```

## Where Custom Kernels Beat cuBLAS

On a standalone, large square FP16 GEMM (`4096x4096x4096`), a tuned Hopper kernel reaches ~900–930 TFLOPS, matching cuBLAS. Custom kernels **beat** cuBLAS in three concrete regimes:

| Regime | Why cuBLAS Loses | Custom Kernel Advantage |
| :--- | :--- | :--- |
| **Fused Epilogues** (GEMM + Bias + SiLU/GELU + Residual + Quantize) | cuBLAS writes the full `fp16` output to HBM and a second kernel reads/writes it back | Epilogue runs in registers before `TMA.store`, eliminating 2 HBM round-trips |
| **Non-Standard Aspect Ratios** (e.g., $M=16$, $N=4096$, $K=14336$) | Heuristic table selects suboptimal tile/Split-K config | Custom persistent scheduler + exact tile fit eliminates wave quantization |
| **Grouped / MoE GEMM** | Separate kernel launches or generic `cublasGemmGroupedBatchedEx` overhead | Single persistent kernel dynamically pulls $(M_e, N_e, K_e)$ work items across experts |

## Progression of Optimizations on H100 (BF16 `4096x4096x4096`)

| Implementation Stage | Achieved TFLOPS | Primary Bottleneck Removed |
| :--- | :--- | :--- |
| Naive `cp.async` + `HMMA` (Ampere port) | ~410 TFLOPS | Warp-level `LDS` overhead and small `HMMA` tiles |
| TMA + `WGMMA` (single-stage, no warp spec) | ~620 TFLOPS | Synchronous TMA stalls between $K$ iterations |
| 5-stage TMA + `WGMMA` Ring Buffer | ~780 TFLOPS | Memory latency hidden behind Tensor Core math |
| Warp-specialized + `setmaxnreg` + L2 Swizzle | ~895 TFLOPS | Producer register waste + L2 cache thrashing |
| + 2x1 TMA Multicast + TMA Store Epilogue | **~925 TFLOPS** | HBM read duplication + epilogue stall |

For writing these Hopper and Blackwell layouts without hundreds of lines of C++ template boilerplate, see [Triton → CUTLASS → CuTe-DSL](03-triton-cutlass-cute-dsl.md) and [DeepSeek FlashMLA and DeepGEMM](../05-ai-written-kernels/01-deepseek-flashmla-and-deepgemm.md).
