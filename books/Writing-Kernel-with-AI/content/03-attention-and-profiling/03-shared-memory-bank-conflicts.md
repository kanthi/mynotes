---
title: Shared Memory Bank Conflicts
---

# Shared Memory Bank Conflicts

On-chip shared memory (SMEM) is the scratchpad that makes tiled GEMM and FlashAttention fast, delivering ~15–20 TB/s of aggregate bandwidth per GPU—an order of magnitude higher than HBM. Yet poorly structured indexing can silently cut that bandwidth by **32x**.

## Hardware Organization: 32 Banks, 4 Bytes Wide

Across every modern NVIDIA architecture (Ampere SM80, Ada SM89, Hopper SM90, Blackwell SM100), shared memory is partitioned into **32 independent memory banks**, each **4 bytes (32 bits) wide**. Successive 32-bit words map round-robin across the 32 banks:

$$\text{bank}(A) = \left\lfloor \frac{A}{4} \right\rfloor \bmod 32$$

where $A$ is the byte offset from the start of the block's shared memory allocation. Each bank can service **one 32-bit word per clock cycle**, giving a theoretical peak of $32 \times 4 = 128\text{ bytes/cycle}$ per SM.

When a 32-thread warp executes a shared memory load (`LDS`) or store (`STS`), the hardware checks the bank indices of all active threads:
- **Conflict-free (1 wavefront)**: All threads access distinct banks, or multiple threads read the **exact same 32-bit address** (which the hardware services via a single **broadcast**).
- **$N$-way bank conflict ($N$ wavefronts)**: $N$ threads in the warp access **different addresses** that fall into the **same bank**. The memory controller serializes the instruction into $N$ sequential cycles, reducing throughput to $1/N$.

> [!NOTE]
> For wide vectorized accesses (`LDS.64` / `float2` or `LDS.128` / `float4`), a 32-thread warp requests 256 or 512 bytes, which exceeds the 128-byte-per-cycle SMEM bus. The hardware splits `LDS.128` into **four 128-byte phases** (8 threads per phase). Bank conflicts are evaluated **within each 8-thread phase**, not across all 32 threads simultaneously.

![Shared memory bank conflicts comparing a 32-way conflict on unpadded 32x32 column reads against conflict-free diagonal striping on padded 32x33 tiles or XOR swizzling.](../../images/diagram-smem-bank-conflicts.svg)

## The Classic 32-Way Conflict: 32×32 Matrix Transpose

Consider transposing a $32 \times 32$ `float` (4-byte) tile in shared memory with a 32×32 thread block:

```cuda
__shared__ float tile[32][32];
int r = threadIdx.y;
int c = threadIdx.x;

// 1. Coalesced row write: bank(r, c) = (32*r + c) % 32 = c -> 0 conflicts
tile[r][c] = in[...];
__syncthreads();

// 2. Column read: thread (c, r) reads tile[c][r]
// Across warp (r fixed, c = 0..31): bank(c, r) = (32*c + r) % 32 = r!
float val = tile[c][r];
```

In step 2, `threadIdx.x` (`c`) varies from `0` to `31` within a warp while `threadIdx.y` (`r`) is constant. Because row stride is 32 floats ($32 \times 4 = 128$ bytes), incrementing `c` advances the byte address by 128 bytes—landing back on **the exact same bank `r`** at 32 different addresses. All 32 threads collide on bank `r`, causing a **32-way bank conflict** (32 wavefronts per `LDS`).

## Fix 1: Padding (`[32][33]`)

The simplest fix is to pad the inner dimension by 1 element (`4` bytes for `float`):

```cuda
__shared__ float tile[32][33];
```

Now the bank mapping is:

$$\text{bank}(r, c) = (33 r + c) \bmod 32 = (r + c) \bmod 32$$

- **Row access** (`r` fixed, `c = 0..31`): $(r + c) \bmod 32$ visits all 32 banks.
- **Column access** (`r` fixed, reading `tile[c][r]` with `c = 0..31`): $(c + r) \bmod 32$ *also* visits all 32 distinct banks!

### Why Padding Breaks Down for `float4` and Tensor Cores

Padding works cleanly for 32-bit `float` tiles, but has two drawbacks in modern Tensor Core and vectorized kernels:
1. **Misaligned rows for `float4` / TMA**: A row of 33 `float`s is 132 bytes, which is not a multiple of 16 bytes. Vectorized `float4` (`LDS.128`) or Hopper TMA (`cp.async.bulk.tensor`) transfers require 16-byte or 128-byte aligned row starts. Padding by 4 `float`s (`[32][36]`) restores 16-byte alignment, but wastes $4 / 32 = 12.5\%$ of precious shared memory capacity.
2. **Non-power-of-two strides**: Address arithmetic with stride 33 or 36 prevents bit-shift optimizations and complicates multi-dimensional CuTe layouts.

## Fix 2: XOR Swizzling (Zero Wasted SRAM)

**XOR swizzling** keeps the physical array power-of-two (`tile[32][32]`, zero wasted bytes, full 16-byte/128-byte alignment) and eliminates bank conflicts by permuting the column index using bitwise XOR with the row index:

$$\text{col}_{\text{phys}}(r, c) = c \oplus r$$

Because bitwise XOR is a bijection on $\{0, 1, \dots, 31\}$:
- Fixing `r` and varying `c` over $0..31$ produces a permutation of $0..31$ $\rightarrow$ **32 distinct banks**.
- Fixing `c` and varying `r` over $0..31$ (column read `tile[c][c ^ r]`) *also* produces a permutation of $0..31$ $\rightarrow$ **32 distinct banks**.

### Generalizing to 16-Bit (`bf16`/`fp16`) and 128-Byte Tensor Core Tiles

For 16-bit types (`__half`, `__nv_bfloat16`), two adjacent elements share a single 4-byte bank, and Tensor Core `ldmatrix` / `wgmma` / TMA instructions operate on **16-byte (8-element) chunks**. A 128-byte row holds 8 chunks (64 elements), spanning all 32 banks (4 banks per chunk).

The standard **128-byte swizzle** (`Swizzle<3, 3, 3>` in CUTLASS/CuTe) XORs the 3-bit chunk index with the 3-bit row index `(row & 7)`:

$$\text{chunk}_{\text{phys}}(r, \text{chunk}) = \text{chunk} \oplus (r \bmod 8)$$

Both row-major `cp.async` / TMA stores (writing 8 chunks across a row) and `ldmatrix` loads (reading 8 rows of 1 chunk each across a warp) hit **0 bank conflicts** while preserving 16-byte alignment and zero wasted SRAM.

## Benchmarkable CUDA Example: Unpadded vs. Padded vs. XOR-Swizzled

```cuda
#include <cuda_runtime.h>

template <int MODE> // 0 = unpadded (32-way conflict), 1 = padded, 2 = XOR swizzled
__global__ void transpose_smem_kernel(const float* __restrict__ in,
                                      float* __restrict__ out,
                                      int width) {
    constexpr int TILE = 32;
    constexpr int PAD = (MODE == 1) ? 1 : 0;
    __shared__ float smem[TILE][TILE + PAD];

    int bx = blockIdx.x * TILE;
    int by = blockIdx.y * TILE;
    int tx = threadIdx.x;
    int ty = threadIdx.y;

    int in_x = bx + tx;
    int in_y = by + ty;
    if (in_x < width && in_y < width) {
        int phys_col = (MODE == 2) ? (tx ^ ty) : tx;
        smem[ty][phys_col] = in[in_y * width + in_x];
    }
    __syncthreads();

    int out_x = by + tx;
    int out_y = bx + ty;
    if (out_x < width && out_y < width) {
        int phys_col = (MODE == 2) ? (ty ^ tx) : ty;
        out[out_y * width + out_x] = smem[tx][phys_col];
    }
}
```

## Verifying Bank Conflicts in Nsight Compute

Never guess whether a swizzle or padding actually worked—verify the hardware counter directly with `ncu`:

```bash
ncu --kernel-name "regex:transpose_smem_kernel" \
    --metrics l1tex__data_bank_conflicts_pipe_lsu_mem_shared_op_ld.sum,\
l1tex__data_bank_conflicts_pipe_lsu_mem_shared_op_st.sum,\
smsp__pcsamp_warps_issue_stalled_mio_throttle.avg.pct_of_peak_sustained_elapsed \
    ./transpose_bench
```

On a $4096 \times 4096$ matrix ($16384$ blocks, $524288$ warps), the three modes produce dramatically different hardware counts:
- **Mode 0 (unpadded)**: `op_ld` bank conflicts $\approx 1.6 \times 10^7$ (31 extra wavefronts per warp read), high `stalled_mio_throttle`.
- **Mode 1 (padded `[32][33]`)**: `op_ld` bank conflicts $= 0$, `op_st` bank conflicts $= 0$.
- **Mode 2 (XOR swizzled `[32][32]`)**: `op_ld` bank conflicts $= 0$, `op_st` bank conflicts $= 0$, with zero padding overhead.
