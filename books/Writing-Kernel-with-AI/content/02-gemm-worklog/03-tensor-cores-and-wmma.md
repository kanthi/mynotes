---
title: 'Tensor Cores & WMMA: The Second Worklog'
---

# Tensor Cores & WMMA: The Second Worklog

On an NVIDIA H100 SXM5, FP32 CUDA cores peak at $67\text{ TFLOP/s}$, while FP16/BF16 Tensor Cores peak at $989\text{ TFLOP/s}$—a **$14.8\times$ compute gap**. On an RTX 4090, the gap is $82.6\text{ TFLOP/s}$ FP32 versus $330\text{ TFLOP/s}$ FP16 Tensor Core (with FP32 accumulation). Writing a warp-tiled FP32 kernel that hits $90\%$ of CUDA core peak still leaves $> 90\%$ of the GPU's matrix silicon idle.

This massive compute jump shifts the roofline ridge point sharply upward:

$$\text{Ridge}_{\text{H100, FP16}} = \frac{989\text{ TFLOP/s}}{3.35\text{ TB/s}} \approx 295.2\text{ FLOP/byte}$$

With $b = 2$ bytes per FP16 element, a block tile of $B_M \times B_N = 128 \times 128$ yields:

$$\text{AI}_{\text{HBM}} = \frac{2 B_M B_N B_K}{2 (B_M B_K + B_K B_N)} = \frac{B_M B_N}{B_M + B_N} = 64.0\text{ FLOP/byte}$$

Even a $256 \times 128$ tile gives $85.3\text{ FLOP/byte}$, meaning Tensor Core GEMMs require both **large block tiles** and **L2-aware CTA scheduling** (swizzling block launch order so adjacent blocks share $A$ and $B$ slabs in L2) to stay compute-bound.

## Warp-Cooperative Matrix Multiply

Unlike scalar `fmaf` instructions where each thread independently computes its own output elements, a Tensor Core instruction is **warp-cooperative** (or **warpgroup-cooperative** on Hopper). All 32 threads in a warp jointly hold the operands and execute a single matrix multiply-accumulate:

$$D_{M \times N} = A_{M \times K} \cdot B_{K \times N} + C_{M \times N}$$

![Warp-cooperative Tensor Core execution showing 32 threads loading 16x16 FP16 fragments A and B into a Tensor Core to accumulate D = A * B + C in FP32 registers.](../../images/diagram-tensor-core-wmma.svg)

For a $16 \times 16 \times 16$ FP16-input, FP32-accumulate tile:
- **Matrix $A$ ($16 \times 16$ FP16)**: $256$ elements ($512$ bytes) distributed across 32 lanes ($8$ FP16 values = $4$ 32-bit registers per thread).
- **Matrix $B$ ($16 \times 16$ FP16)**: $256$ elements ($512$ bytes) distributed across 32 lanes ($8$ FP16 values = $4$ 32-bit registers per thread).
- **Accumulator $C/D$ ($16 \times 16$ FP32)**: $256$ elements ($1024$ bytes) distributed across 32 lanes ($8$ FP32 registers per thread).

The Tensor Core hardware executes $2 \times 16 \times 16 \times 16 = 8192$ FLOPs in a single warp-level instruction.

## Level 1: The `nvcuda::wmma` C++ API

CUDA exposes warp-level Tensor Core operations through `<mma.h>` in the `nvcuda::wmma` namespace. `wmma` treats the per-lane register distribution as an opaque `fragment` type, letting the compiler handle SMEM-to-register mapping.

```cpp
#include <cuda_fp16.h>
#include <mma.h>
using namespace nvcuda;

template <int BM = 64, int BN = 64, int BK = 16>
__global__ void gemm_wmma_tiled(
    const half* __restrict__ A,
    const half* __restrict__ B,
    float* __restrict__ C,
    int M, int N, int K
) {
    // 4x4 warps of 16x16 = 64x64 block tile (16 warps = 512 threads)
    __shared__ half As[BM][BK];
    __shared__ half Bs[BK][BN];

    const int warp_id = threadIdx.x >> 5;
    const int warp_row = warp_id / 4; // [0, 4)
    const int warp_col = warp_id % 4; // [0, 4)

    wmma::fragment<wmma::matrix_a, 16, 16, 16, half, wmma::row_major> frag_a;
    wmma::fragment<wmma::matrix_b, 16, 16, 16, half, wmma::row_major> frag_b;
    wmma::fragment<wmma::accumulator, 16, 16, 16, float> frag_c;
    wmma::fill_fragment(frag_c, 0.0f);

    const half* A_block = A + blockIdx.y * BM * K;
    const half* B_block = B + blockIdx.x * BN;

    for (int k_base = 0; k_base < K; k_base += BK) {
        // Collaborative load: 512 threads load 64x16=1024 halfs (2 halfs/thread)
        for (int idx = threadIdx.x; idx < BM * BK; idx += blockDim.x) {
            int r = idx / BK, c = idx % BK;
            As[r][c] = A_block[r * K + k_base + c];
        }
        for (int idx = threadIdx.x; idx < BK * BN; idx += blockDim.x) {
            int r = idx / BN, c = idx % BN;
            Bs[r][c] = B_block[(k_base + r) * N + c];
        }
        __syncthreads();

        wmma::load_matrix_sync(frag_a, &As[warp_row * 16][0], BK);
        wmma::load_matrix_sync(frag_b, &Bs[0][warp_col * 16], BN);
        wmma::mma_sync(frag_c, frag_a, frag_b, frag_c);

        __syncthreads();
    }

    float* C_warp = C + (blockIdx.y * BM + warp_row * 16) * N + (blockIdx.x * BN + warp_col * 16);
    wmma::store_matrix_sync(C_warp, frag_c, N, wmma::mem_row_major);
}
```

### Why Production Kernels Outgrow `wmma`

`wmma` is ideal for rapid prototyping, but it hits three structural walls in high-performance kernels:

1. **Opaque fragment layout**: You cannot reliably index `(row, col)` inside `frag_c.x[i]` to apply row-wise Softmax reductions (needed in FlashAttention) or bias/activation epilogues without spilling through SMEM.
2. **Coarse tile granularity**: `wmma` fixes `16x16x16` (or `32x8x16` / `8x32x16`), whereas hardware natively executes `m16n8k16` (`mma.sync`), which allows finer register tiling across `M` and `N`.
3. **Suboptimal SMEM-to-register movement**: `wmma::load_matrix_sync` cannot express custom XOR-swizzled SMEM layouts, leaving SMEM bank conflicts unresolved.

## Level 2: PTX `mma.sync`, `ldmatrix`, and SMEM Swizzling

Dropping down to inline PTX (`mma.sync` and `ldmatrix`) exposes the exact hardware register layout. On Ampere, Ada, and Hopper, the canonical FP16 Tensor Core instruction is `mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32`, which computes a $16 \times 8$ output from $16 \times 16$ $A$ and $16 \times 8$ $B$.

For any lane $t \in [0, 32)$, define:

$$\text{group} = \lfloor t / 4 \rfloor \in [0, 8), \qquad \text{lane\_in\_group} = t \bmod 4 \in [0, 4)$$

Each thread holds **4 FP32 accumulator elements** (`d[0..3]`) at known coordinates:
- `d[0], d[1]` $\to$ row `group`, columns `lane_in_group * 2` and `lane_in_group * 2 + 1`
- `d[2], d[3]` $\to$ row `group + 8`, columns `lane_in_group * 2` and `lane_in_group * 2 + 1`

Because the exact `(row, col)` of every register is known at compile time, fused epilogues (bias add, RoPE, GELU, FlashAttention online rescaling) execute directly in registers with zero SMEM round-trips.

### Hardware-Transposed Loads with `ldmatrix`

Populating `A` ($16 \times 16$ FP16 = four $8 \times 8$ sub-tiles) manually via `LDS.32` would require multiple instructions per thread. The `ldmatrix.sync.aligned.m8n8.x4.shared.b16` instruction lets all 32 threads in a warp supply 32 SMEM row addresses (one $8$-element FP16 row per thread across four $8 \times 8$ matrices), and the SMEM crossbar routes the elements directly into the exact `mma.sync` register layout across all 32 lanes in a single instruction:

```cpp
// Load four 8x8 FP16 tiles (16x16) from SMEM into 4x32-bit registers (a0..a3)
uint32_t smem_ptr = __cvta_generic_to_shared(&As[row_idx][col_idx]);
uint32_t a0, a1, a2, a3;
asm volatile(
    "ldmatrix.sync.aligned.m8n8.x4.shared.b16 {%0, %1, %2, %3}, [%4];\n"
    : "=r"(a0), "=r"(a1), "=r"(a2), "=r"(a3)
    : "r"(smem_ptr)
);
```

### Eliminating Bank Conflicts with XOR Swizzling

Consider `As[16][16]` in FP16 ($2$ bytes/element). One row is $16 \times 2 = 32$ bytes ($8$ SMEM banks). During `ldmatrix`, threads `0..7` read rows `0..7` at column `0`:
- Thread `0` reads row `0` $\to$ banks `0..7`
- Thread `4` reads row `4` $\to$ byte offset $4 \times 32 = 128$ bytes $\to$ **banks `0..7` again!**

Rows `0` and `4` collide on the exact same 8 banks, causing an **8-way (or 2-way/4-way depending on phase) bank conflict**. Padding `As[16][16 + 8]` wastes SMEM and breaks 128-bit alignment.

Instead, production kernels (CUTLASS, CuTe, Triton) use **XOR swizzling**: when storing or loading row `r` and 16-byte chunk `c_vec` in SMEM, permute the column chunk index by:

$$c_{\text{swizzled}} = c_{\text{vec}} \oplus (r \bmod 8)$$

Every row shifts its 16-byte chunks across the 8 bank-groups (`0..7`), guaranteeing that all 8 rows hit distinct banks during `ldmatrix` while preserving 16-byte alignment for `cp.async` and `LDS.128`.

## Architectural Progression: `wgmma` (Hopper) and `tcgen05` (Blackwell)

Tensor Core programming has evolved beyond single-warp `mma.sync`:

| Generation | Instruction | Cooperation Scope | Operand Source | Accumulator Location |
| :--- | :--- | :--- | :--- | :--- |
| Ampere / Ada | `mma.sync` | 1 warp (32 threads) | Registers (`A`, `B`) | Registers (`C/D`) |
| Hopper (SM90) | `wgmma.mma_async` | 1 warpgroup (128 threads) | SMEM descriptor (`A` optional reg, `B` SMEM) | Registers (`C/D`) |
| Blackwell (SM100) | `tcgen05.mma` | 1 or 2 CTAs | SMEM / TMEM | Dedicated Tensor Memory (`TMEM`) |

On Hopper, `wgmma.mma_async` reads $B$ (and optionally $A$) directly from shared memory via 64-bit matrix descriptors, freeing hundreds of registers per thread and running asynchronously alongside Tensor Memory Accelerator (TMA) bulk loads. On Blackwell, `tcgen05.mma` moves the accumulator out of the general-purpose register file into dedicated on-chip **Tensor Memory (`TMEM`)**, allowing a single instruction to multiply tiles as large as $128 \times 256 \times 16$ across a 2-CTA cluster without register pressure.

> [!NOTE]
> Even with `mma.sync` or `wgmma` saturating the Tensor Core pipeline, a GEMM kernel can still lose $10\%$–$40\%$ of its throughput when the total number of output tiles is not an exact multiple of the GPU's SM count. Solving that tail-wave imbalance is the subject of [Split-K and Stream-K: The Last Wave of a GEMM](04-split-k-and-stream-k.md).
