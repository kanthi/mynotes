---
title: The CUDA Programming Model & GPU Puzzles
---
# The CUDA Programming Model & GPU Puzzles

CUDA exposes GPU hardware through a two-level abstraction: you write a **scalar program for a single thread**, and the compiler and hardware execute thousands of those threads concurrently in lockstep groups across Streaming Multiprocessors (SMs). Mastering the mapping between logical indices and physical hardware units is the difference between a correct kernel and a fast one.

## SIMT Execution vs. CPU SIMD

On a CPU with AVX-512, you explicitly program 16-wide vector registers (`__m512`) and handle tail elements and masks yourself. On an NVIDIA GPU, you write scalar C++ code for one thread, and the hardware groups **32 consecutive threads into a warp** using the **Single Instruction, Multiple Threads (SIMT)** model.

- **Lockstep execution**: All 32 threads in a warp share an instruction fetch/decode stream and execute the same instruction in a given cycle, each with its own 32-bit registers and local state.
- **Warp divergence**: When threads in the same warp take different branches of an `if/else`, the hardware executes both paths sequentially, using an active execution mask to disable threads on the inactive path. Starting with Volta (SM70) and continuing through Hopper/Blackwell, **Independent Thread Scheduling** maintains a per-thread program counter and call stack, allowing fine-grained interleaving, though divergent branches still cut throughput in half.
- **Explicit reconvergence**: Use `__syncwarp(mask)` when threads within a warp must reconverge before exchanging data via warp shuffle intrinsics or shared memory.

## The Thread Hierarchy

CUDA organizes threads into a three-tier (four-tier on Hopper/Blackwell) hierarchy:

| Logical Unit | Scope & Hardware Mapping | Synchronization Primitive | Shared State |
| :--- | :--- | :--- | :--- |
| **Thread** | 1 lane of a warp | — | Private registers, local memory |
| **Warp** | 32 threads (hardware scheduling unit) | `__syncwarp()` | Warp shuffle (`__shfl_*_sync`) |
| **Thread Block (CTA)** | Up to 1,024 threads; runs on **1 SM** | `__syncthreads()` | Shared Memory (SMEM) |
| **Cluster** (SM90+) | Group of co-scheduled blocks across SMs | `cluster.sync()` | Distributed Shared Memory (DSMEM) |
| **Grid** | Entire kernel launch across all SMs | Kernel boundary / `cudaDeviceSynchronize()` | Global Memory (HBM) |

> [!IMPORTANT]
> Threads in different thread blocks cannot safely synchronize with `__syncthreads()`, and CUDA makes no guarantee about the order in which blocks execute on SMs (or even that two blocks run concurrently, unless launched as a cooperative grid or SM90+ cluster).

## Indexing Math and Grid-Stride Loops

For a 1D launch with `blockDim.x` threads per block and `gridDim.x` blocks, the global thread index is:

```cpp
int idx = blockIdx.x * blockDim.x + threadIdx.x;
```

For a 2D grid over a row-major matrix of shape $(M, N)$ (with $M$ rows and $N$ columns):

```cpp
int col = blockIdx.x * blockDim.x + threadIdx.x;
int row = blockIdx.y * blockDim.y + threadIdx.y;
```

Notice why `x` maps to `col` and `y` maps to `row`: consecutive `threadIdx.x` values belong to the same warp, so mapping `threadIdx.x` to the innermost contiguous dimension (`col`) ensures adjacent threads access adjacent memory addresses (`row * N + col`).

### Grid-Stride Loops

Instead of launching one thread per element (`grid = ceil(N / block)`), a **grid-stride loop** launches a fixed number of blocks (for instance, a multiple of the GPU's SM count) and strides across the array:

```cpp
__global__ void scale_grid_stride(int n, float alpha, float* __restrict__ x) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    int stride = gridDim.x * blockDim.x;
    for (int i = idx; i < n; i += stride) {
        x[i] *= alpha;
    }
}
```

Grid-stride loops decouple grid dimensions from problem size, handle arbitrarily large $N$ without hitting `gridDim` limits, allow debugging with a single thread (`<<<1, 1>>>`), and amortize per-block initialization overhead.

## Asynchronous Launches and Error Handling

Kernel launches (`kernel<<<grid, block, smem, stream>>>(...)`) are **asynchronous** with respect to the host CPU: control returns to C++ immediately after the command is pushed into the CUDA stream queue. Always wrap CUDA API calls and check both synchronous launch errors (`cudaPeekAtLastError`) and asynchronous execution errors (`cudaDeviceSynchronize`).

```cpp
#include <cstdio>
#include <cstdlib>
#include <cuda_runtime.h>

#define CUDA_CHECK(call)                                                     \
    do {                                                                     \
        cudaError_t err__ = (call);                                          \
        if (err__ != cudaSuccess) {                                          \
            std::fprintf(stderr, "CUDA error at %s:%d: %s\n", __FILE__,      \
                         __LINE__, cudaGetErrorString(err__));               \
            std::exit(EXIT_FAILURE);                                         \
        }                                                                    \
    } while (0)
```

## Five GPU Puzzles

Each puzzle below isolates a core CUDA programming pattern. Every kernel assumes standard error-checked allocation and launch via `CUDA_CHECK`.

### Puzzle 1: Guarded 1D Map

Compute $y_i = \max(0, x_i)$ (ReLU) for $N$ elements where $N$ is not a multiple of `blockDim.x`.

```cpp
__global__ void relu_kernel(int n, const float* __restrict__ x, float* __restrict__ y) {
    int idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        float val = x[idx];
        y[idx] = val > 0.0f ? val : 0.0f;
    }
}
```

**Key constraint**: The `if (idx < n)` guard prevents out-of-bounds reads/writes in the final partial block. Never place `__syncthreads()` inside a conditional that only some threads in the block evaluate—if `idx < n` skips a barrier, the remaining threads deadlock.

### Puzzle 2: 2D Matrix Broadcast

Add a 1D bias vector $b \in \mathbb{R}^N$ to every row of matrix $A \in \mathbb{R}^{M \times N}$: $C_{r, c} = A_{r, c} + b_c$.

```cpp
__global__ void add_bias_2d(int M, int N,
                            const float* __restrict__ A,
                            const float* __restrict__ b,
                            float* __restrict__ C) {
    int col = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (row < M && col < N) {
        C[row * N + col] = A[row * N + col] + b[col];
    }
}
```

**Why it works**: Across a warp (varying `threadIdx.x`, fixed `threadIdx.y`), `row` is constant and `col` increases by 1 per thread. Both `A[row * N + col]` and `b[col]` are contiguous across the warp, coalescing global loads.

### Puzzle 3: 1D Stencil with Shared-Memory Halo

Compute a 1D 3-point stencil $y_i = w_0 x_{i-1} + w_1 x_i + w_2 x_{i+1}$ (clamping out-of-bounds indices to zero) without reading each element of $x$ three times from global memory.

```cpp
constexpr int BLOCK_SIZE = 256;
constexpr int RADIUS = 1;

__global__ void stencil_1d(int n, const float* __restrict__ x,
                           float* __restrict__ y,
                           float w0, float w1, float w2) {
    __shared__ float smem[BLOCK_SIZE + 2 * RADIUS];

    int g_idx = blockIdx.x * BLOCK_SIZE + threadIdx.x;
    int l_idx = threadIdx.x + RADIUS;

    // Load interior element
    smem[l_idx] = (g_idx < n) ? x[g_idx] : 0.0f;

    // Load left and right halos using the first 2*RADIUS threads
    if (threadIdx.x < RADIUS) {
        int left_g = g_idx - RADIUS;
        smem[threadIdx.x] = (left_g >= 0 && left_g < n) ? x[left_g] : 0.0f;

        int right_g = g_idx + BLOCK_SIZE;
        smem[l_idx + BLOCK_SIZE] = (right_g < n) ? x[right_g] : 0.0f;
    }

    __syncthreads();

    if (g_idx < n) {
        y[g_idx] = w0 * smem[l_idx - 1] + w1 * smem[l_idx] + w2 * smem[l_idx + 1];
    }
}
```

**Key constraint**: `__syncthreads()` is reached unconditionally by every thread in the block *after* all threads have finished writing `smem` and *before* any thread reads its neighbors.

### Puzzle 4: Block-Level Parallel Reduction

Sum an array of $N$ floats using a two-stage warp-shuffle + shared-memory reduction. Avoid the classic textbook bug of `if (tid % (2 * stride) == 0)` which causes heavy warp divergence.

```cpp
__device__ __forceinline__ float warp_reduce_sum(float val) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        val += __shfl_down_sync(0xffffffff, val, offset);
    }
    return val;
}

__global__ void block_reduce_sum(int n, const float* __restrict__ x,
                                 float* __restrict__ block_sums) {
    __shared__ float warp_totals[32];  // Max 1024 threads / 32 = 32 warps

    int tid = threadIdx.x;
    int idx = blockIdx.x * blockDim.x + tid;
    int lane = tid & 31;
    int warp_id = tid >> 5;

    float val = (idx < n) ? x[idx] : 0.0f;
    val = warp_reduce_sum(val);

    if (lane == 0) {
        warp_totals[warp_id] = val;
    }
    __syncthreads();

    // First warp reduces the per-warp partial sums
    if (warp_id == 0) {
        int num_warps = (blockDim.x + 31) >> 5;
        val = (tid < num_warps) ? warp_totals[tid] : 0.0f;
        val = warp_reduce_sum(val);
        if (tid == 0) {
            block_sums[blockIdx.x] = val;
        }
    }
}
```

**Why `__shfl_down_sync` wins**: Threads within a warp exchange register values directly without touching shared memory or calling `__syncthreads()`, eliminating shared-memory bank conflicts and synchronization barriers for the inner 5 reduction steps.

### Puzzle 5: Warp-Level Inclusive Prefix Sum (Scan)

Compute the inclusive prefix sum $y_i = \sum_{j=0}^{i} x_j$ within a 32-thread warp using Hillis-Steele doubling over `__shfl_up_sync`.

```cpp
__device__ __forceinline__ float warp_inclusive_scan(float val) {
    int lane = threadIdx.x & 31;
    for (int offset = 1; offset < 32; offset <<= 1) {
        float neighbor = __shfl_up_sync(0xffffffff, val, offset);
        if (lane >= offset) {
            val += neighbor;
        }
    }
    return val;
}
```

Notice that `__shfl_up_sync` must be executed by **all 32 active lanes** in the mask `0xffffffff` before the `if (lane >= offset)` guard—calling the shuffle inside the `if` would yield undefined values for lanes near the boundary if they were excluded from the instruction.
