---
title: 'GEMM Worklog II: Registers & Warp Tiling'
---

# GEMM Worklog II: Registers & Warp Tiling

Shared-memory tiling with one thread per output element stalls at $\le 8\text{ FLOP/byte}$ HBM arithmetic intensity and saturates the shared-memory load/store unit (LSU) with two `LDS.32` instructions per `FFMA`. Breaking both limits requires adding two more levels to the tiling hierarchy—**Warp Tiles** and **Thread Register Tiles**—so that each thread accumulates a 2D patch of $C$ in its private register file.

![4-level GEMM tiling hierarchy from Grid to 128x128 Block Tile in shared memory, 64x64 Warp Tiles, and 8x8 Thread Register Tiles.](../../images/diagram-gemm-warptiling.svg)

## The 4-Level Hierarchy and Arithmetic Intensity

Consider a block tile of size $B_M \times B_N = 128 \times 128$ with $B_K = 8$, partitioned across $256$ threads ($8$ warps), where each thread owns a $T_M \times T_N = 8 \times 8$ output patch in registers.

1. **HBM-to-SMEM Arithmetic Intensity**:
   $$\text{AI}_{\text{HBM}} = \frac{2 B_M B_N B_K}{b (B_M B_K + B_K B_N)} = \frac{2}{4 \left(\frac{1}{128} + \frac{1}{128}\right)} = 32.0\text{ FLOP/byte}$$
   At $32.0\text{ FLOP/byte}$, HBM traffic is no longer the bottleneck on an H100 SXM5 (FP32 ridge point $20.0\text{ FLOP/byte}$).

2. **SMEM-to-Register Arithmetic Intensity**:
   For each step $k \in [0, B_K)$, a thread loads $T_M$ elements of $A$ and $T_N$ elements of $B$ from SMEM into registers, then computes the outer product $T_M \times T_N$ ($2 T_M T_N$ FLOPs):
   $$\text{AI}_{\text{SMEM}} = \frac{2 T_M T_N}{b (T_M + T_N)} = \frac{2 \times 8 \times 8}{4 (8 + 8)} = 2.0\text{ FLOP/byte}$$
   Compared to the $1 \times 1$ SMEM-tiled kernel ($\text{AI}_{\text{SMEM}} = 0.25\text{ FLOP/byte}$), SMEM traffic per FLOP drops by **$8\times$**. When paired with 128-bit vectorized loads (`LDS.128` via `float4`), each thread issues only $4$ load instructions ($2$ for $A$, $2$ for $B$) to feed $64$ `FFMA` instructions—a $16:1$ compute-to-load instruction ratio.

### Why 2D Register Tiling Beats 1D Register Tiling

If a thread instead computed a 1D column of $T_M = 8, T_N = 1$ outputs, it would load $8 + 1 = 9$ floats from SMEM for $8$ FMAs ($\text{AI}_{\text{SMEM}} = \frac{16}{36} = 0.44\text{ FLOP/byte}$). The 2D outer product achieves quadratic compute growth ($T_M T_N$) against linear register-load growth ($T_M + T_N$).

### Register File Budget and Occupancy Tradeoff

Each thread in an $8 \times 8$ register-tiled kernel holds:
- $64$ accumulator registers (`regC[8][8]`)
- $16$ input fragment registers (`regA[8]`, `regB[8]`)
- $\sim 24$ registers for loop counters, pointers, and predicates

Total usage is $\approx 104$ registers per thread. With $256$ threads per block, one block consumes $\sim 26,624$ registers. On an SM with $65,536$ 32-bit registers, **2 blocks per SM** ($512$ active threads, $25\%$–$33\%$ occupancy) fit concurrently without spilling to local memory. Because each thread exposes $64$ independent `FFMA`s per $k$-step (high instruction-level parallelism, ILP), $25\%$–$33\%$ occupancy is sufficient to hide both `FFMA` pipeline latency ($4$–$6$ cycles) and `LDS.128` latency ($\sim 20$–$30$ cycles).

> [!CAUTION]
> Exceeding $128$ registers per thread with $256$ threads/block drops residency to $1$ block/SM ($32,768$ registers), or triggers register spilling (`STL`/`LDL` to local memory) if `__launch_bounds__` forces 2 blocks. Always inspect register counts with `nvcc --ptxas-options=-v`.

## Why Warp Tiling Matters

Assigning threads in a flat $16 \times 16$ grid across a $128 \times 128$ block tile gives each warp a $2 \times 16$ strip of thread tiles ($16 \times 128$ elements). That wide, thin strip causes poor SMEM broadcast efficiency: $2$ rows of $A$ are shared across $16$ columns, while $16$ columns of $B$ span $512$ bytes ($4\times$ the width of SMEM's 32 banks).

**Warp Tiling** groups the 32 threads of a warp into a compact 2D tile $W_M \times W_N$ (for example, $W_M = 64, W_N = 32$ with $8$ warps arranged as $2 \times 4$ warps per $128 \times 128$ block, or $W_M = 64, W_N = 64$ with $4$ warps). Within a $64 \times 32$ warp tile, the 32 lanes form an $8 \times 4$ grid of $8 \times 8$ thread tiles:

- `warp_row = warp_id / 4` ($\in \{0, 1\}$, offset `warp_row * 64`)
- `warp_col = warp_id % 4` ($\in \{0, 1, 2, 3\}$, offset `warp_col * 32`)
- `lane_row = lane_id / 4` ($\in [0, 8)$, offset `lane_row * 8`)
- `lane_col = lane_id % 4` ($\in [0, 4)$, offset `lane_col * 8`)

This layout maximizes SMEM bank-level symmetry:
1. Across `lane_col = 0..3`, threads read $4$ contiguous `8`-float segments of `Bs[k][warp_col * 32 + lane_col * 8]` ($32$ floats = $128$ bytes = all $32$ banks once, zero conflicts).
2. Across `lane_row = 0..7`, all $4$ lanes in a row read the same `8`-float segment of `As`, serviced by SMEM broadcast.

## Transposing `As` in Shared Memory for `LDS.128`

In row-major $A$, elements along a column $k$ (`As[row][k]`) are separated by stride $B_K$. A thread loading `regA[0..7]` from `As[row + 0..7][k]` would have to issue $8$ scalar `LDS.32` instructions.

By storing `As` **transposed** in shared memory as `As[BK][BM]` (`As[k][row]`), the $8$ elements needed by a thread for a fixed `k` become contiguous in SMEM. When loading `A` from global memory via `float4` (`LDG.E.128`), each thread unpacks the $4$ floats along $K$ and scatters them into `As[k + 0..3][row]`. During compute, `regA[0..7]` is loaded with just two `LDS.128` (`float4`) instructions:

```cpp
// Global -> SMEM (transposed A) using 128-bit vectorized loads
float4 tmpA = reinterpret_cast<const float4*>(&A[a_row * K + a_col])[0];
As[a_col_local + 0][a_row_local] = tmpA.x;
As[a_col_local + 1][a_row_local] = tmpA.y;
As[a_col_local + 2][a_row_local] = tmpA.z;
As[a_col_local + 3][a_row_local] = tmpA.w;
```

For `B`, row-major global layout already places $N$ contiguously, so `float4` loads from `B` write directly to `Bs[b_row_local][b_col_local]` with a single `STS.128` instruction.

## Complete Warp-Tiled FP32 Kernel

The following kernel implements `BM=128, BN=128, BK=8, WM=64, WN=32, TM=8, TN=8` with $256$ threads ($8$ warps) per block, assuming $M, N, K$ are multiples of $128, 128, 8$ respectively and pointers are 16-byte aligned:

```cpp
template <int BM = 128, int BN = 128, int BK = 8,
          int WM = 64,  int WN = 32,  int TM = 8, int TN = 8>
__global__ void __launch_bounds__(256, 2)
gemm_warptiled(
    const float* __restrict__ A,
    const float* __restrict__ B,
    float* __restrict__ C,
    int M, int N, int K
) {
    // Transposed As for vectorized LDS.128 reads along M
    __shared__ float As[BK][BM];
    __shared__ float Bs[BK][BN];

    const int tid = threadIdx.x;
    const int warp_id = tid >> 5;
    const int lane_id = tid & 31;

    // Warp placement in 128x128 block: 2x4 warps of 64x32
    const int warp_row = warp_id / 4;
    const int warp_col = warp_id % 4;

    // Thread placement in 64x32 warp: 8x4 threads of 8x8
    const int lane_row = lane_id / 4;
    const int lane_col = lane_id % 4;

    // Global-to-SMEM load coordinates (256 threads, float4 = 4 floats/thread)
    // A tile: 128 x 8 = 1024 floats = 256 float4s (1 float4 per thread)
    const int a_load_row = tid / 2;        // [0, 128)
    const int a_load_col = (tid % 2) * 4;  // {0, 4}

    // B tile: 8 x 128 = 1024 floats = 256 float4s (1 float4 per thread)
    const int b_load_row = tid / 32;       // [0, 8)
    const int b_load_col = (tid % 32) * 4; // [0, 128) step 4

    const float* A_block = A + blockIdx.y * BM * K;
    const float* B_block = B + blockIdx.x * BN;
    float* C_block = C + blockIdx.y * BM * N + blockIdx.x * BN;

    float regC[TM][TN] = {0.0f};
    float regA[TM];
    float regB[TN];

    for (int k_base = 0; k_base < K; k_base += BK) {
        // 1. Vectorized HBM -> SMEM load
        float4 tmpA = reinterpret_cast<const float4*>(
            &A_block[a_load_row * K + k_base + a_load_col])[0];
        As[a_load_col + 0][a_load_row] = tmpA.x;
        As[a_load_col + 1][a_load_row] = tmpA.y;
        As[a_load_col + 2][a_load_row] = tmpA.z;
        As[a_load_col + 3][a_load_row] = tmpA.w;

        reinterpret_cast<float4*>(&Bs[b_load_row][b_load_col])[0] =
            reinterpret_cast<const float4*>(
                &B_block[(k_base + b_load_row) * N + b_load_col])[0];

        __syncthreads();

        // 2. Outer-product accumulation in registers
        const int m_off = warp_row * WM + lane_row * TM;
        const int n_off = warp_col * WN + lane_col * TN;

        #pragma unroll
        for (int k = 0; k < BK; ++k) {
            reinterpret_cast<float4*>(&regA[0])[0] =
                reinterpret_cast<const float4*>(&As[k][m_off])[0];
            reinterpret_cast<float4*>(&regA[4])[0] =
                reinterpret_cast<const float4*>(&As[k][m_off + 4])[0];

            reinterpret_cast<float4*>(&regB[0])[0] =
                reinterpret_cast<const float4*>(&Bs[k][n_off])[0];
            reinterpret_cast<float4*>(&regB[4])[0] =
                reinterpret_cast<const float4*>(&Bs[k][n_off + 4])[0];

            #pragma unroll
            for (int m = 0; m < TM; ++m) {
                #pragma unroll
                for (int n = 0; n < TN; ++n) {
                    regC[m][n] = fmaf(regA[m], regB[n], regC[m][n]);
                }
            }
        }

        __syncthreads();
    }

    // 3. Vectorized Register -> HBM store
    const int c_m_off = warp_row * WM + lane_row * TM;
    const int c_n_off = warp_col * WN + lane_col * TN;

    #pragma unroll
    for (int m = 0; m < TM; ++m) {
        reinterpret_cast<float4*>(&C_block[(c_m_off + m) * N + c_n_off])[0] =
            reinterpret_cast<const float4*>(&regC[m][0])[0];
        reinterpret_cast<float4*>(&C_block[(c_m_off + m) * N + c_n_off + 4])[0] =
            reinterpret_cast<const float4*>(&regC[m][4])[0];
    }
}
```

## Software Pipelining and Double Buffering

In `gemm_warptiled`, the HBM load (`LDG.E.128`) and the compute loop sit on opposite sides of `__syncthreads()`, exposing the full $400$–$800$ cycle HBM latency once every $B_K = 8$ steps. Two hardware mechanisms hide this latency:

1. **SMEM Double Buffering**: Allocate `As[2][BK][BM]` and `Bs[2][BK][BN]` (doubling SMEM from $8\text{ KB}$ to $16\text{ KB}$ per block). While warps compute from buffer `stage ^ 1`, the next `k_base + BK` tile is prefetched into `stage` using Ampere/Hopper `cp.async` (`cuda::memcpy_async`), which bypasses the register file entirely (`HBM -> SMEM` without consuming `regA`/`regB` or intermediate registers).
2. **Register Double Buffering**: Inside the `k` loop, prefetch `regA_next` and `regB_next` for `k + 1` before executing the `64` `fmaf` instructions for `k`, hiding the $20$–$30$ cycle `LDS.128` latency behind `FFMA` throughput.

> [!TIP]
> On modern architectures (Ada/Hopper/Blackwell), a well-pipelined warp-tiled FP32 kernel reaches $85\%$–$92\%$ of cuBLAS SGEMM throughput. However, FP32 CUDA cores represent only a fraction of peak silicon FLOPs: achieving $10\times$–$30\times$ higher throughput requires programming the matrix-multiply units directly, covered in [Tensor Cores & WMMA: The Second Worklog](03-tensor-cores-and-wmma.md).
