---
title: 'The Memory Hierarchy in Anger: Matrix Transpose'
---
# The Memory Hierarchy in Anger: Matrix Transpose

Out-of-place matrix transpose ($B = A^T$, where $A \in \mathbb{R}^{M \times N}$ and $B \in \mathbb{R}^{N \times M}$) performs zero FLOPs—it is purely data movement. Because its arithmetic intensity is zero, any inefficiency in global memory coalescing or shared-memory bank access immediately exposes itself in wall-clock time.

## GPU Memory Spaces and Transaction Mechanics

| Memory Space | Scope | Typical Size (H100 SM90) | Aggregate Bandwidth | Latency |
| :--- | :--- | :--- | :--- | :--- |
| Registers | Per-thread | $256\text{ KiB}$ / SM ($65{,}536 \times 32$-bit) | $> 80\text{ TB/s}$ | $1\text{–}4$ cycles |
| Shared Memory / L1 | Per-block (SMEM) / Per-SM (L1) | Up to $228\text{ KiB}$ / SM (configurable) | $\sim 33\text{ TB/s}$ | $\sim 20\text{–}30$ cycles |
| L2 Cache | Device-wide | $50\text{ MiB}$ | $\sim 12\text{ TB/s}$ | $\sim 200$ cycles |
| Global Memory (HBM3) | Device-wide | $80\text{ GiB}$ | $3.35\text{ TB/s}$ | $\sim 400\text{–}600$ cycles |

### Global Memory Coalescing

Global memory is serviced in **32-byte sectors** (four sectors form a 128-byte L1/L2 cache line). When a warp of 32 threads executes a global load or store, the memory unit coalesces all 32 addresses into the minimum number of 32-byte sectors required to satisfy the warp:

- **Coalesced (100% efficiency)**: 32 consecutive `float`s (`base + 0, base + 4, ..., base + 124`) span $128\text{ bytes} = 4$ sectors. Every fetched byte is used.
- **Strided (catastrophic waste)**: Accessing column elements `A[tid * N]` with $N \ge 8$ places each thread's 4-byte `float` in a different 32-byte sector. The hardware fetches $32 \times 32 = 1{,}024\text{ bytes}$ to satisfy $128\text{ bytes}$ of useful data—wasting **$87.5\%$** of DRAM bandwidth (or **$96.875\%$** on 128-byte L1 lines if uncached/write-through).

### Shared Memory Banks

Shared memory is divided into **32 equally sized banks** of 4-byte (32-bit) width. Successive 32-bit words map to successive banks:

$$\text{bank}(\text{word\_index}) = \text{word\_index} \bmod 32 = \left(\frac{\text{byte\_address}}{4}\right) \bmod 32$$

- If 32 threads in a warp access 32 **distinct** banks, all 32 accesses complete in a single transaction.
- If multiple threads read the **same** 32-bit word, hardware broadcasts it in one transaction.
- If $k$ threads access **different** words that map to the **same** bank, the accesses serialize into $k$ sequential transactions—an **$k$-way bank conflict**.

## Progressive Matrix Transpose Optimization

We measure each implementation on a $4096 \times 4096$ FP32 matrix ($64\text{ MiB}$ read + $64\text{ MiB}$ write = $128\text{ MiB}$ total traffic) using `TILE_DIM = 32` and `BLOCK_ROWS = 8` (256 threads per block, each thread transposing 4 elements for instruction-level parallelism and register reuse).

### Stage 1: Copy Baseline (Upper Bound)

Before transposing, measure a pure copy kernel (`B[idx] = A[idx]`) with the same tile geometry. Both reads and writes are fully coalesced, establishing the practical HBM bandwidth ceiling ($\sim 85\text{–}90\%$ of $B_{\text{peak}}$).

```cpp
constexpr int TILE_DIM = 32;
constexpr int BLOCK_ROWS = 8;

__global__ void copy_tiled(int M, int N,
                           const float* __restrict__ A,
                           float* __restrict__ B) {
    int x = blockIdx.x * TILE_DIM + threadIdx.x;
    int y = blockIdx.y * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < N && (y + j) < M) {
            B[(y + j) * N + x] = A[(y + j) * N + x];
        }
    }
}
```

### Stage 2: Naive Transpose (Uncoalesced Global Writes)

Swapping indices directly in global memory breaks coalescing on one side:

```cpp
__global__ void transpose_naive(int M, int N,
                                const float* __restrict__ A,
                                float* __restrict__ B) {
    int x = blockIdx.x * TILE_DIM + threadIdx.x;
    int y = blockIdx.y * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < N && (y + j) < M) {
            // Read is coalesced (consecutive x), write is strided by M!
            B[x * M + (y + j)] = A[(y + j) * N + x];
        }
    }
}
```

Across a warp (`threadIdx.x = 0..31`), `A[(y + j) * N + x]` reads 32 contiguous floats (4 sectors), while `B[x * M + (y + j)]` writes to 32 addresses separated by $4M$ bytes (32 separate sectors). Expect $4\times\text{–}8\times$ lower bandwidth than Stage 1.

### Stage 3: Shared-Memory Tiled Transpose (Hits 32-Way Bank Conflicts)

To coalesce **both** global reads and global writes, load a $32 \times 32$ tile into shared memory along rows (coalesced global read), synchronize, and write out to the transposed block coordinates along columns of the shared tile (coalesced global write):

```cpp
__global__ void transpose_smem(int M, int N,
                               const float* __restrict__ A,
                               float* __restrict__ B) {
    __shared__ float tile[TILE_DIM][TILE_DIM];

    int x = blockIdx.x * TILE_DIM + threadIdx.x;
    int y = blockIdx.y * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < N && (y + j) < M) {
            tile[threadIdx.y + j][threadIdx.x] = A[(y + j) * N + x];
        }
    }
    __syncthreads();

    // Transpose block coordinates in the output grid
    x = blockIdx.y * TILE_DIM + threadIdx.x;
    y = blockIdx.x * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < M && (y + j) < N) {
            // Coalesced global write, BUT 32-way SMEM bank conflict on read!
            B[(y + j) * M + x] = tile[threadIdx.x][threadIdx.y + j];
        }
    }
}
```

Look closely at `tile[threadIdx.x][threadIdx.y + j]`. Because `tile` has row stride `32`, element `(r, c)` has word offset $32r + c$, which maps to:

$$\text{bank}(r, c) = (32r + c) \bmod 32 = c \bmod 32$$

Every thread in a warp has the same `threadIdx.y + j` ($c$ is constant across the warp!) and `threadIdx.x` varying from $0$ to $31$. All 32 threads hit the **exact same bank** $c$, causing a **32-way bank conflict**.

### Stage 4: Padding for Zero Bank Conflicts

Adding one dummy column (`TILE_DIM + 1 = 33`) shifts the row stride to 33:

```cpp
__shared__ float tile[TILE_DIM][TILE_DIM + 1];
```

Now element `(r, c)` has word offset $33r + c$, and its bank index is:

$$\text{bank}(r, c) = (33r + c) \bmod 32 = (r + c) \bmod 32$$

As `threadIdx.x` ($r$) sweeps $0 \dots 31$ with fixed $c$, $(r + c) \bmod 32$ sweeps all 32 distinct banks—zero bank conflicts on both the row-wise write and the column-wise read! Performance now matches the Stage 1 copy baseline within a few percent.

### Stage 5: XOR Swizzling (Zero Memory Overhead)

Padding wastes $1 / 32 \approx 3.1\%$ of shared memory capacity and breaks power-of-two alignment required by vectorized `float4` loads or Tensor Core `ldmatrix` instructions. Modern kernels (CUTLASS, Triton, FlashAttention) instead use **XOR swizzling**:

$$\text{smem\_col}(r, c) = c \oplus r$$

Because XOR is a bijection on $\{0, \dots, 31\}$ for any fixed $r$ and any fixed $c$:
- Writing `(r, c ^ r)` with varying $c$ (global read phase) visits all 32 banks.
- Reading `(r, c ^ r)` with varying $r$ and fixed $c$ (global write phase) visits all 32 distinct columns, and since $\text{bank}(r, c \oplus r) = (32r + (c \oplus r)) \bmod 32 = c \oplus r$, all 32 threads still hit 32 distinct banks with **zero wasted bytes**.

```cpp
__global__ void transpose_swizzled(int M, int N,
                                   const float* __restrict__ A,
                                   float* __restrict__ B) {
    __shared__ float tile[TILE_DIM][TILE_DIM];

    int x = blockIdx.x * TILE_DIM + threadIdx.x;
    int y = blockIdx.y * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < N && (y + j) < M) {
            int r = threadIdx.y + j;
            int c = threadIdx.x;
            tile[r][c ^ r] = A[(y + j) * N + x];
        }
    }
    __syncthreads();

    x = blockIdx.y * TILE_DIM + threadIdx.x;
    y = blockIdx.x * TILE_DIM + threadIdx.y;

    for (int j = 0; j < TILE_DIM; j += BLOCK_ROWS) {
        if (x < M && (y + j) < N) {
            int r = threadIdx.x;
            int c = threadIdx.y + j;
            B[(y + j) * M + x] = tile[r][c ^ r];
        }
    }
}
```

## Summary of Optimization Stages

| Kernel Variant | Global Read | Global Write | SMEM Bank Conflicts | Typical HBM Efficiency |
| :--- | :--- | :--- | :--- | :--- |
| `copy_tiled` (Baseline) | Coalesced | Coalesced | N/A | $85\text{–}90\%$ |
| `transpose_naive` | Coalesced | Strided ($M$) | N/A | $15\text{–}30\%$ |
| `transpose_smem` | Coalesced | Coalesced | 32-way on read | $55\text{–}70\%$ |
| `transpose_smem` (`+1` pad) | Coalesced | Coalesced | 0 (Conflict-free) | $85\text{–}90\%$ |
| `transpose_swizzled` | Coalesced | Coalesced | 0 (Conflict-free, 0 pad) | $85\text{–}90\%$ |

> [!TIP]
> For large matrices where $M$ or $N$ is a power of two, `B` partition camping in L2/DRAM channels can also occur; diagonal block swizzling (`blockIdx` remapping) spreads concurrent writes evenly across memory controllers.
