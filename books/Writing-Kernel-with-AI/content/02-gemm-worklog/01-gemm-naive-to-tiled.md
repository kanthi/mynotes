---
title: 'GEMM Worklog I: Naive to Tiled'
---

# GEMM Worklog I: Naive to Tiled

General Matrix Multiplication (GEMM) computes:

$$C = \alpha (A \cdot B) + \beta C$$

where $A \in \mathbb{R}^{M \times K}$, $B \in \mathbb{R}^{K \times N}$, and $C \in \mathbb{R}^{M \times N}$. Setting $\alpha = 1$ and $\beta = 0$ isolates the core contraction:

$$C_{i,j} = \sum_{k=0}^{K-1} A_{i,k} B_{k,j}$$

Every output element requires $K$ fused multiply-add (FMA) operations ($2K$ FLOPs), giving a total operation count of $2MNK$ FLOPs. Under an ideal cache that loads $A$ and $B$ from HBM once and writes $C$ once in FP32 ($b = 4$ bytes per element), the minimum HBM traffic is $4(MK + KN + MN)$ bytes. The theoretical upper-bound arithmetic intensity is:

$$\text{AI}_{\text{ideal}} = \frac{2MNK}{4(MK + KN + MN)}$$

For a square matrix with $M = N = K = 4096$, $\text{AI}_{\text{ideal}} = \frac{4096}{6} \approx 682.7\text{ FLOP/byte}$. Compare this against the FP32 ridge point of modern GPUs: an NVIDIA H100 SXM5 delivers $\sim 67\text{ TFLOP/s}$ FP32 at $3.35\text{ TB/s}$ HBM3 bandwidth ($\text{ridge} = 20.0\text{ FLOP/byte}$), and an RTX 4090 delivers $\sim 82.6\text{ TFLOP/s}$ at $1.008\text{ TB/s}$ GDDR6X ($\text{ridge} = 81.9\text{ FLOP/byte}$). Mathematically, large GEMM is deeply compute-bound. Achieving that bound in hardware requires systematically eliminating redundant HBM and shared-memory (SMEM) traffic.

## Kernel 0: Naive Global-Memory GEMM and Coalescing

The simplest CUDA kernel assigns one thread to each output coordinate $(i, j)$ and loops over $k \in [0, K)$ directly in global memory:

```cpp
__global__ void gemm_naive(
    const float* __restrict__ A,
    const float* __restrict__ B,
    float* __restrict__ C,
    int M, int N, int K
) {
    // Coalesced mapping: threadIdx.x varies along columns (N),
    // threadIdx.y varies along rows (M).
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    int col = blockIdx.x * blockDim.x + threadIdx.x;

    if (row < M && col < N) {
        float acc = 0.0f;
        for (int k = 0; k < K; ++k) {
            acc += A[row * K + k] * B[k * N + col];
        }
        C[row * N + col] = acc;
    }
}
```

### Thread-to-Coordinate Mapping and Coalescing

In row-major storage, adjacent columns $j$ and $j+1$ are contiguous in memory. Within a warp of 32 threads, `threadIdx.x` increments fastest. Mapping `col` to `threadIdx.x` produces two distinct warp access patterns inside the `k` loop:

1. **`B[k * N + col]`**: Consecutive lanes $0 \dots 31$ read $B_{k, j}, B_{k, j+1}, \dots, B_{k, j+31}$. This is a contiguous 128-byte aligned range, serviced by a single 128-byte L1/L2 cache-line transaction (or four 32-byte sectors).
2. **`A[row * K + k]`**: For a $32 \times 1$ or $16 \times 16$ block where `threadIdx.y` is constant across a half-warp or full warp, all 32 lanes read the exact same address `A[row * K + k]`. The memory unit broadcasts a single 4-byte scalar to all lanes.

Swapping `row` and `col` (`row = blockIdx.x * blockDim.x + threadIdx.x`) breaks coalescing catastrophically: consecutive lanes in a warp read `A[row * K + k]` with stride $K$ floats ($4K$ bytes). For $K = 4096$, every load of `A` triggers 32 separate 32-byte sector fetches ($1024$ bytes transferred for $128$ bytes used, $87.5\%$ wasted bandwidth), while `C` writes suffer the same 32-sector penalty.

### Why Naive GEMM Hits the Memory Wall

Even with coalesced `col` mapping, each thread performs $2K$ global memory reads ($8K$ bytes) for $2K$ FLOPs:

$$\text{AI}_{\text{naive}} = \frac{2K\text{ FLOPs}}{8K\text{ bytes}} = 0.25\text{ FLOP/byte}$$

At $0.25\text{ FLOP/byte}$ on an H100 ($3.35\text{ TB/s}$), peak achievable performance is bounded by:

$$P_{\text{naive}} \le 3.35\text{ TB/s} \times 0.25\text{ FLOP/byte} = 0.838\text{ TFLOP/s}$$

That is **$1.25\%$** of the H100's $67\text{ TFLOP/s}$ FP32 peak, even assuming zero L2 cache misses on `A` and `B` reuse across blocks. Without explicit on-chip caching, L1/L2 capacity thrashing prevents systematic reuse across the $M$ and $N$ dimensions.

## Kernel 1: Shared-Memory Tiling

To convert global reuse into on-chip reuse, partition $C$ into $B_M \times B_N$ thread-block tiles and march along $K$ in slabs of width $B_K$. Each thread block collaboratively loads a $B_M \times B_K$ tile of $A$ and a $B_K \times B_N$ tile of $B$ into shared memory (`__shared__`), synchronizes, and computes the outer-product sum over the $B_K$ slab.

$$\text{AI}_{\text{SMEM-tile}} = \frac{2 B_M B_N B_K}{b (B_M B_K + B_K B_N)} = \frac{2}{b \left(\frac{1}{B_N} + \frac{1}{B_M}\right)}$$

Notice that $B_K$ cancels out of the HBM arithmetic intensity! Increasing $B_M$ and $B_N$ directly raises HBM arithmetic intensity. For square tiles $B_M = B_N = T$ in FP32 ($b = 4$):

$$\text{AI}_{\text{SMEM-tile}} = \frac{2}{4 \cdot (2 / T)} = \frac{T}{4}\text{ FLOP/byte}$$

With $T = 32$ ($32 \times 32 = 1024$ threads per block, the hardware maximum per block on NVIDIA GPUs), $\text{AI}_{\text{SMEM-tile}} = 8.0\text{ FLOP/byte}$—a **$32\times$ reduction in HBM traffic** compared to the naive kernel.

```cpp
template <int BM, int BN, int BK>
__global__ void gemm_smem_tiled(
    const float* __restrict__ A,
    const float* __restrict__ B,
    float* __restrict__ C,
    int M, int N, int K
) {
    __shared__ float As[BM][BK];
    __shared__ float Bs[BK][BN];

    const int tx = threadIdx.x; // [0, BN)
    const int ty = threadIdx.y; // [0, BM)
    const int row = blockIdx.y * BM + ty;
    const int col = blockIdx.x * BN + tx;

    float acc = 0.0f;

    for (int k_base = 0; k_base < K; k_base += BK) {
        // Collaborative load into SMEM with zero-padding on out-of-bounds
        int a_col = k_base + tx;
        As[ty][tx] = (row < M && a_col < K) ? A[row * K + a_col] : 0.0f;

        int b_row = k_base + ty;
        Bs[ty][tx] = (b_row < K && col < N) ? B[b_row * N + col] : 0.0f;

        // Barrier 1: all threads must finish writing As and Bs before any reads
        __syncthreads();

        #pragma unroll
        for (int k = 0; k < BK; ++k) {
            acc += As[ty][k] * Bs[k][tx];
        }

        // Barrier 2: all threads must finish reading As and Bs before next tile overwrites them
        __syncthreads();
    }

    if (row < M && col < N) {
        C[row * N + col] = acc;
    }
}
```

> [!WARNING]
> Omitting the second `__syncthreads()` at the end of the `k_base` loop introduces a classic warp race condition. Fast warps that finish the `k` inner loop early will immediately enter the next `k_base` iteration and overwrite `As` and `Bs` while slower warps are still reading the previous tile.

### Bounds Checking and Zero-Padding

When $M, N,$ or $K$ is not an exact multiple of $B_M, B_N,$ or $B_K$, branching inside the inner `for (int k = 0; k < BK; ++k)` loop would serialize control flow and inhibit unrolling. Instead, the load phase clamps out-of-bounds reads to `0.0f` in shared memory. Because `0.0f * x == 0.0f`, the inner accumulation loop stays completely branch-free, and only the final global store checks `row < M && col < N`.

### Shared Memory Bank Layout for `32 x 32` Tiles

NVIDIA shared memory is organized into 32 banks, each 4 bytes (32 bits) wide, cycling across consecutive 4-byte words. In `gemm_smem_tiled<32, 32, 32>`:

- **`Bs[k][tx]`**: Across a warp (`tx = 0..31`, `ty` constant), lane `tx` accesses bank `(k * 32 + tx) % 32 = tx`. All 32 lanes hit 32 distinct banks—zero bank conflicts.
- **`As[ty][k]`**: Within a single warp of 32 threads (`tx = 0..31`, `ty` constant), every lane reads the exact same `As[ty][k]`. Shared memory hardware services all 32 lanes with a single broadcast—zero bank conflicts.

## The Next Bottleneck: Shared-Memory Bandwidth

Although SMEM tiling cuts HBM traffic by $32\times$, it hits two fundamental ceilings that cap performance far below FP32 peak:

1. **Block-size ceiling**: One thread per output element limits $B_M \times B_N \le 1024$ (the max threads per block). Thus $T \le 32$, capping HBM arithmetic intensity at $8.0\text{ FLOP/byte}$—still below the H100 ($20.0$) and RTX 4090 ($81.9$) ridge points.
2. **SMEM-to-register bandwidth wall**: Inside the `k` loop, every single FMA (`acc += As[ty][k] * Bs[k][tx]`) issues **two** 32-bit shared-memory load instructions (`LDS.32`) for **one** `FFMA` instruction. On Ampere/Hopper SMs, the SMEM read bandwidth per cycle is 128 bytes/SM/cycle (32 banks $\times$ 4 bytes), while FP32 FMA throughput is 128 FMAs/SM/cycle (Ada/Ampere) or 128 FP32 cores/SM (Hopper). Requiring 8 bytes of SMEM reads per FMA (256 bytes/cycle for 128 FMAs, or 2 `LDS` instructions per `FFMA`) saturates the SMEM and LSU pipelines at $\le 50\%$ of compute peak, and stalls warps on `LDS` scoreboard dependencies.

| Kernel | Block Tile | HBM AI (FP32) | SMEM Loads / FMA | Primary Bottleneck |
| :--- | :--- | :--- | :--- | :--- |
| Naive (uncoalesced) | $1 \times 1$ | $0.031\text{ FLOP/B}$ (effective) | $0$ | Uncoalesced HBM sectors |
| Naive (coalesced) | $1 \times 1$ | $0.25\text{ FLOP/B}$ | $0$ | HBM bandwidth |
| SMEM Tiled ($T=16$) | $16 \times 16$ | $4.0\text{ FLOP/B}$ | $2$ (`LDS.32`) | HBM + SMEM bandwidth |
| SMEM Tiled ($T=32$) | $32 \times 32$ | $8.0\text{ FLOP/B}$ | $2$ (`LDS.32`) | SMEM bandwidth + block thread limit |

Breaking both ceilings requires decoupling thread count from output tile size: each thread must compute a $T_M \times T_N$ sub-tile of $C$ in registers, amortizing both HBM and SMEM loads across multiple FMAs. That 4-level hierarchy—Grid, Block, Warp, and Thread Register Tile—is developed in [GEMM Worklog II: Registers & Warp Tiling](02-gemm-registers-and-warptiling.md), using the bounds established in [The Roofline Model & Hardware Limits](../01-parallelism-cpu-to-gpu/02-roofline-model-and-limits.md).
