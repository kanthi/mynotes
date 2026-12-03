---
title: 'Beyond NVIDIA: AMD ROCm (CDNA3 / HIP) and Google TPU (Pallas / Mosaic)'
---
# Beyond NVIDIA: AMD ROCm (CDNA3 / HIP) and Google TPU (Pallas / Mosaic)

![Three accelerator execution models comparing NVIDIA Hopper/Blackwell 32-lane warp and SMEM/TMEM, AMD CDNA3 MI300X 64-lane wavefront and 64KB LDS across 8 XCDs, and Google TPU MXU systolic array with explicit DMA to VMEM](../../images/diagram-rocm-hip-tpu-pallas.svg)

Writing portable high-performance kernels across non-NVIDIA accelerators requires adapting to fundamentally different execution widths, memory hierarchies, and synchronization models. Porting a CUDA kernel verbatim to HIP or a GPU tiling strategy verbatim to TPU typically leaves $40\%$ to $70\%$ of peak hardware throughput on the table.

## Architectural Comparison: NVIDIA, AMD CDNA3, and Google TPU

| Hardware Axis | NVIDIA Hopper (H100) | AMD CDNA3 (MI300X) | Google TPU (v5p / v6e) |
| :--- | :--- | :--- | :--- |
| **SIMT / Vector Width** | 32-lane Warp | 64-lane Wavefront (`wave64`) | Scalar + Vector Unit (8×128 VPU) |
| **Matrix Engine** | Tensor Core (`wgmma`, 4 warps) | Matrix Core (`MFMA`, 1 wavefront) | Systolic Array (`MXU`, 128×128 / 256×256) |
| **On-Chip Scratchpad** | 228 KB SMEM / SM | 64 KB LDS / CU | 16–32 MB VMEM / TensorCore (explicit DMA) |
| **Chiplet / Die Topology** | Monolithic die (132 SMs) | 8 XCDs × 38 CUs (304 CUs total) | 1 or 2 TensorCores per chip |
| **Last-Level Cache** | 50 MB L2 | 256 MB Infinity Cache (MALL) | None (explicit HBM ↔ VMEM DMA) |
| **Async Data Movement** | TMA (`cp.async.bulk.tensor`) | `buffer_load_lds` (global → LDS) | Hardware DMA engine (compiler-scheduled) |

## AMD ROCm: CDNA3 (MI300X) and HIP

AMD's CDNA3 architecture (MI300X / MI325X) exposes **HIP**, a C++ programming model syntactically close to CUDA, but diverges in three critical hardware behaviors: **64-lane wavefronts**, **64 KB LDS capacity**, and **8-XCD NUMA/cache topology**.

### Wavefront Width (`wave64`) and Shuffle Pitfalls

On CDNA3, `warpSize == 64` (unlike NVIDIA's `32`). Any CUDA kernel that hardcodes `32`, `0xFFFFFFFF` ballot masks, or 5-bit lane offsets breaks silently on CDNA3:

- Ballot intrinsics (`__ballot_sync` / `__ballot`) return a `uint64_t` (`unsigned long long`) bitmask, not `uint32_t`.
- Tree reductions across a warp/wavefront require **6** `__shfl_xor` steps (`offset = 32, 16, 8, 4, 2, 1`), not 5.
- Shared memory (LDS) is **64 KB per Compute Unit (CU)**—less than one-third of H100's 228 KB SMEM. Kernels sized for 128 KB+ tiles per CTA fail to compile or drop to 1 CTA per CU with severe occupancy loss unless tile sizes $(B_M, B_N, B_K)$ are shrunk or register-cached.

### Matrix Cores (`MFMA`) and XCD-Aware Scheduling

CDNA3 Matrix Fused Multiply-Add (`MFMA`) instructions operate at the **single-wavefront** level (64 threads), avoiding Hopper's 4-warp `wgmma` requirement. For example, `v_mfma_f32_16x16x16_bf16` computes a $16 \times 16 \times 16$ BF16 tile accumulated in FP32 across 64 lanes, where each lane holds 4 `bf16` inputs and 4 `fp32` accumulators.

```cpp
#include <hip/hip_runtime.h>
#include <hip/hip_bf16.h>

// Portable warp/wavefront reduction using __HIP_PLATFORM_AMD__ / __CUDA_ARCH__
__device__ __forceinline__ float wave_reduce_sum(float val) {
    for (int offset = warpSize / 2; offset > 0; offset >>= 1) {
        val += __shfl_xor(val, offset);
    }
    return val;
}

// CDNA3 16x16x16 BF16 -> FP32 MFMA intrinsic wrapper
using bf16x4 = __attribute__((__vector_size__(4 * sizeof(short)))) short;
using fp32x4 = __attribute__((__vector_size__(4 * sizeof(float)))) float;

__device__ __forceinline__ fp32x4 mfma_16x16x16_bf16(
    bf16x4 a_frag, bf16x4 b_frag, fp32x4 c_acc)
{
#if defined(__gfx942__) // MI300X / MI300A (CDNA3)
    return __builtin_amdgcn_mfma_f32_16x16x16bf16_1k(a_frag, b_frag, c_acc, 0, 0, 0);
#else
    return c_acc;
#endif
}
```

Because MI300X comprises **8 Accelerator Complex Dies (XCDs)**, each with its own L2 slice (4 MB per XCD) sharing a 256 MB Infinity Cache (MALL), default linear CTA-to-CU scheduling (`blockIdx.x`) scatters adjacent $M$-tiles across different XCDs, thrashing L2 locality. Remapping `blockIdx.x` into **XCD-local swizzles** (grouped by `xcd_id = pid % 8` or chunked by `num_cus_per_xcd = 38`) restores L2 cache reuse across neighboring GEMM tiles and typically yields a $10\%$–$20\%$ speedup on MI300X.

> [!NOTE]
> On CDNA3, `buffer_load_dwordx4` instructions with `lds` bit set stream data directly from global memory into LDS without consuming VGPRs as staging registers—the architectural counterpart to Ampere/Hopper `cp.async`.

## Google TPU: Systolic Arrays, VMEM, and Pallas / Mosaic

Google TPUs (v5e, v5p, v6e Trillium) discard the SIMT warp-scheduler model entirely. A TPU TensorCore is a **single-threaded VLIW processor** driving:
- A **Matrix Multiply Unit (MXU):** A $128 \times 128$ (or $256 \times 256$ on v6e) systolic array that executes matrix multiplications in hardware every cycle once weights are loaded.
- A **Vector Processing Unit (VPU):** An $8 \times 128$ vector register file (8 sublanes $\times$ 128 lanes) that executes elementwise ops, reductions, and transposes.
- **VMEM (Vector Memory):** A large, flat software-managed SRAM ($16\text{ MB}$–$32\text{ MB}$) fed exclusively by **explicit asynchronous DMA engines** from HBM.

There is no hardware cache between HBM and the MXU, and no warp scheduler to hide memory latency by swapping warps. Latency hiding on TPU relies 100% on **compiler-scheduled double/triple buffering** (`DMA_in(tile k+1)` overlapped with `Compute(tile k)` and `DMA_out(tile k-1)`).

### Writing TPU Kernels in JAX Pallas (Mosaic Backend)

**Pallas** (`jax.experimental.pallas`) is JAX's kernel DSL, lowered to **Mosaic** (MLIR-based TPU compiler). Rather than indexing individual threads, a Pallas kernel describes:
1. **`grid`:** The iteration space of tiles executed sequentially or pipelined by the TPU core.
2. **`BlockSpec`:** Maps each grid coordinate `(i, j, k)` to a slice of an HBM tensor to DMA into VMEM.
3. **Kernel body:** Pure array operations on VMEM `Ref`s (`x_ref[...]`, `jnp.dot`, `pl.dot`) that lower to VPU and MXU instructions.

```python
import jax
import jax.numpy as jnp
from jax.experimental import pallas as pl
from jax.experimental.pallas import tpu as pltpu

def matmul_pallas_kernel(x_ref, y_ref, o_ref, *, k_steps: int):
    # Initialize accumulator in VMEM/registers on k == 0
    @pl.when(pl.program_id(2) == 0)
    def _init():
        o_ref[...] = jnp.zeros_like(o_ref)

    # Load (BM, BK) and (BK, BN) from VMEM; execute on 128x128 MXU
    x = x_ref[...]
    y = y_ref[...]
    o_ref[...] += jnp.dot(x, y, preferred_element_type=jnp.float32)

def tpu_matmul(x: jax.Array, y: jax.Array, bm: int = 128, bn: int = 128, bk: int = 128) -> jax.Array:
    M, K = x.shape
    _, N = y.shape
    grid = (M // bm, N // bn, K // bk)
    return pl.pallas_call(
        lambda x_ref, y_ref, o_ref: matmul_pallas_kernel(
            x_ref, y_ref, o_ref, k_steps=K // bk
        ),
        out_shape=jax.ShapeDtypeStruct((M, N), jnp.float32),
        grid_spec=pltpu.PrefetchScalarGridSpec(
            num_scalar_prefetch=0,
            grid=grid,
            in_specs=[
                pl.BlockSpec((bm, bk), lambda i, j, k: (i, k)),
                pl.BlockSpec((bk, bn), lambda i, j, k: (k, j)),
            ],
            out_specs=pl.BlockSpec((bm, bn), lambda i, j, k: (i, j)),
        ),
        compiler_params=pltpu.TPUCompilerParams(
            dimension_semantics=("parallel", "parallel", "arbitrary")
        ),
    )(x, y)
```

Three TPU-specific rules govern Pallas performance:
1. **Tile alignment to `(8, 128)`:** VMEM and VPU registers are physically laid out as $8 \text{ sublanes} \times 128 \text{ lanes}$. Tiles whose last two dimensions are not multiples of $(8, 128)$ force expensive VPU repacking or padding waste.
2. **Accumulation in VMEM without HBM round-trips:** Because `dimension_semantics=("parallel", "parallel", "arbitrary")` keeps the reduction axis `k` inside the same core's pipeline, `o_ref` stays resident in VMEM across all `K // bk` steps and is DMA'd to HBM only once at the end of the `k`-loop.
3. **Explicit `vmem` capacity budgeting:** Exceeding VMEM (e.g., 16 MB on v5e) with oversized `BlockSpec` shapes or too many pipeline stages triggers compiler spill errors (`VMEM allocation failed`).

> [!TIP]
> When porting attention or custom reductions to TPU Pallas, avoid small tile sizes like `BLOCK_M = 16` common in CUDA. Use `BLOCK_M >= 128` and `BLOCK_N >= 128` (or `512` for FlashAttention on v5p/v6e) so each MXU dispatch amortizes VPU softmax overhead and saturates the systolic array.
