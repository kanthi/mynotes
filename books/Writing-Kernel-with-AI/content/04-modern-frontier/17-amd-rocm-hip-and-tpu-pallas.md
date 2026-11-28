---
title: 'Beyond NVIDIA: AMD ROCm (CDNA3 / HIP) and Google TPU (Pallas / Mosaic)'
---

# Beyond NVIDIA: AMD ROCm (CDNA3 / HIP) and Google TPU (Pallas / Mosaic)

## Thesis

Every mental model built on NVIDIA GPUs—32-lane warps, 228 KB shared memory, L1/L2 hardware caches, and Tensor Core `mma`—breaks silently when you move to other AI silicon. **AMD CDNA3 (MI300X)** looks like CUDA on the surface (`hipify`, Triton), yet executes **64-lane wavefronts (`wave64`)**, splits 304 Compute Units across **8 XCD chiplets** with only **64 KB LDS** per CU, and uses explicit **MFMA** accumulator registers (`AGPR`). **Google TPU (v5p / v6e)** abandons SIMT threads and hardware caches altogether: it is a single-threaded vector + **128×128 (or 256×256) systolic MXU** machine fed by explicit **DMA** transfers into a software-managed **16–32 MB VMEM** scratchpad programmed via **JAX Pallas / Mosaic**.

![Three accelerator mental models comparing NVIDIA Hopper/Blackwell 32-lane warp and SMEM/TMEM, AMD CDNA3 MI300X 64-lane wavefront and 64KB LDS across 8 XCDs, and Google TPU MXU systolic array with explicit DMA to VMEM.](../../images/diagram-rocm-hip-tpu-pallas.svg)

## Mental model

| Hardware Dimension | NVIDIA H100 (Hopper) | AMD MI300X (CDNA3 / `gfx942`) | Google TPU v5p / v6e |
| :--- | :--- | :--- | :--- |
| **Execution unit** | 32-lane Warp (SIMT) | **64-lane Wavefront** (`wave64`) | **Single-thread SIMD/VLIW** (no warp divergence) |
| **Matrix engine** | `WGMMA` (128 threads, 4 warps) | **`MFMA`** (`v_mfma_f32_16x16x16_bf16`, 64 lanes) | **128×128 / 256×256 Systolic MXU** |
| **On-chip SRAM** | Up to 228 KB SMEM + L1 cache | **64 KB LDS** per CU + 256 MB Infinity Cache | **16–32 MB VMEM** (software scratchpad, **no data cache**) |
| **Memory movement** | `LDG`/`STG`, `cp.async`, TMA | `buffer_load`, `ds_read`, async global→LDS | **Explicit DMA** (`pl.BlockSpec` / `pltpu.async_copy`) |
| **Primary kernel stack** | CUDA C++, CuTe, Triton | HIP C++, Composable Kernel, Triton | **JAX Pallas + Mosaic** compiler |

## Worked examples

### 1. AMD CDNA3 (MI300X): Wavefront64, 64 KB LDS, and XCD-aware swizzling

Four architectural differences matter immediately when writing HIP or Triton for MI300X (`gfx942`):

1. **Wavefront64 changes reductions and occupancy:** A 64-bit ballot mask (`__ballot` returns `uint64_t`, not `unsigned`), and warp-shuffle butterfly reductions need 6 steps (`offset = 32, 16, 8, 4, 2, 1`) instead of 5. In Triton, `num_warps=4` already spawns $4 \times 64 = 256$ threads.
2. **64 KB LDS limits software-pipelining depth:** H100 can buffer 4–5 GEMM stages in 228 KB SMEM; MI300X's 64 KB LDS forces **`num_stages <= 2`** (often `num_stages=1` or `2` with `waves_per_eu=2`) or occupancy collapses to 1 workgroup/CU.
3. **Separate VGPRs and AGPRs:** CDNA2/CDNA3 provides 256 vector registers (`VGPR`) *plus* 256 Matrix Accumulator registers (`AGPR`) per SIMD, letting `MFMA` results sit in `AGPR` without starving address/load registers.
4. **8 XCD chiplets need XCD-aware CTA swizzling:** MI300X packs 304 CUs across 8 chiplets (**XCDs**), each with its own local L2 slice. Linear CTA launch (`pid = 0, 1, 2, ...`) round-robins consecutive tiles across XCDs (`pid % 8`), thrashing L2 reuse. Swizzling `pid` so **groups of consecutive workgroups map to the same XCD** boosts GEMM L2 hit rate substantially.

**HIP C++ MFMA micro-pattern (requires ROCm `hipcc` to compile):**

```cpp
// hip_mfma_example.hip — CDNA3 16x16x16 BF16 MFMA intrinsic + wave64 reduction
#include <hip/hip_runtime.h>
#include <hip/hip_bf16.h>

using bf16x4 = __attribute__((__vector_size__(4 * sizeof(short)))) short;
using fp32x4 = __attribute__((__vector_size__(4 * sizeof(float)))) float;

__global__ void mfma_16x16x16_demo(const __hip_bfloat16* A, const __hip_bfloat16* B, float* C) {
    int lane = threadIdx.x & 63; // Wavefront64!
    fp32x4 acc = {0.0f, 0.0f, 0.0f, 0.0f};

    // Each of the 64 lanes supplies 4 bf16 values for A and B (covering 16x16x16)
    bf16x4 a_frag = *reinterpret_cast<const bf16x4*>(A + lane * 4);
    bf16x4 b_frag = *reinterpret_cast<const bf16x4*>(B + lane * 4);

    // Built-in CDNA3 matrix FMA: C[16x16] += A[16x16] * B[16x16]
    acc = __builtin_amdgcn_mfma_f32_16x16x16bf16_1k(a_frag, b_frag, acc, 0, 0, 0);

    // Store 4 fp32 outputs per lane
    int row_group = lane / 16;
    int col = lane % 16;
    for (int i = 0; i < 4; ++i) {
        int row = row_group * 4 + i;
        C[row * 16 + col] = acc[i];
    }
}
```

**Triton config tuning for ROCm CDNA3:**

```python
# rocm_triton_hints.py — AMD-specific Triton autotune parameters (gfx942)
import triton

CDNA3_GEMM_CONFIGS = [
    triton.Config(
        {
            "BLOCK_M": 128,
            "BLOCK_N": 128,
            "BLOCK_K": 64,
            "GROUP_M": 8,
            # AMD Triton extensions: waves_per_eu controls VGPR pressure vs latency hiding;
            # matrix_instr_nonkdim selects 16x16 vs 32x32 MFMA instruction shape.
            "waves_per_eu": 2,
            "matrix_instr_nonkdim": 16,
        },
        num_warps=4,    # 4 * 64 = 256 threads per workgroup
        num_stages=2,   # Fits inside 64 KB LDS cleanly
    ),
]
```

### 2. Google TPU (Pallas / Mosaic): Explicit DMA into VMEM and `(8, 128)` tiles

Programming a TPU in **JAX Pallas** feels completely different from CUDA or HIP because **there is no hardware cache and no warp scheduler**:

- **Your kernel runs as a single instruction stream** per TensorCore. Vector instructions operate directly on `(8, 128)` registers (`8` sublanes × `128` lanes).
- **VMEM is your explicit L1+L2:** Any tensor you touch inside the kernel must be moved from HBM into **VMEM** ahead of time using `pl.BlockSpec` (which Mosaic turns into pipelined asynchronous DMA transfers overlapped with MXU execution!).
- **Tile sizes must respect `(8, 128)` alignment:** A `[128, 128]` `bfloat16` tile maps cleanly to one MXU step; a `[17, 33]` tile wastes most of the vector unit and forces expensive masked unaligned loads.

```python
# pallas_tpu_matmul.py — Blocked matmul on TPU via JAX Pallas + BlockSpec DMA pipelining
# Requires JAX + TPU runtime (or Pallas interpret=True on CPU) to execute.
import jax
import jax.numpy as jnp
from jax.experimental import pallas as pl
from jax.experimental.pallas import tpu as pltpu


def matmul_kernel(x_ref, y_ref, o_ref, *, k_steps: int):
    """Runs inside a single TPU TensorCore with x_ref, y_ref, o_ref already DMA'd into VMEM."""
    @pl.when(pl.program_id(2) == 0)
    def _zero_acc():
        o_ref[...] = jnp.zeros_like(o_ref)

    # Accumulate in fp32 using MXU (jnp.dot lowers to TPU MXU systolic instructions)
    acc = o_ref[...]
    acc += jnp.dot(x_ref[...], y_ref[...], preferred_element_type=jnp.float32)
    o_ref[...] = acc


def pallas_matmul(x: jax.Array, y: jax.Array, bm: int = 128, bn: int = 128, bk: int = 128) -> jax.Array:
    m, k = x.shape
    _, n = y.shape
    assert m % bm == 0 and n % bn == 0 and k % bk == 0

    grid = (m // bm, n // bn, k // bk)
    # BlockSpec tells Mosaic how to DMA-stream [bm, bk] and [bk, bn] slices into VMEM
    # and double-buffer across the reduction axis (k)!
    return pl.pallas_call(
        lambda x_r, y_r, o_r: matmul_kernel(x_r, y_r, o_r, k_steps=k // bk),
        out_shape=jax.ShapeDtypeStruct((m, n), jnp.float32),
        grid_spec=pltpu.PrefetchScalarGridSpec(
            num_scalar_prefetch=0,
            in_specs=[
                pl.BlockSpec((bm, bk), lambda i, j, kk: (i, kk)),
                pl.BlockSpec((bk, bn), lambda i, j, kk: (kk, j)),
            ],
            out_specs=pl.BlockSpec((bm, bn), lambda i, j, kk: (i, j)),
        ),
        compiler_params=pltpu.CompilerParams(dimension_semantics=("parallel", "parallel", "arbitrary")),
    )(x, y)
```

Notice the `dimension_semantics=("parallel", "parallel", "arbitrary")` annotation: marking the third grid dimension `"arbitrary"` (instead of `"parallel"`) tells Mosaic that `o_ref` is accumulated across `kk`, so Mosaic keeps `o_ref` resident in VMEM across the entire $K$-loop and only DMAs the finished `[128, 128]` tile back to HBM once!

### 3. Runnable CPU lab: simulating XCD L2 swizzle & TPU `(8, 128)` VMEM alignment

You do not need an MI300X or TPU v5p on your desk to verify the two biggest non-NVIDIA scheduling invariants—**XCD-grouped CTA mapping** and **VMEM tile sizing**:

```python
# arch_invariants.py — Verify MI300X XCD swizzle locality and TPU VMEM tile budget on CPU
def linear_xcd_schedule(num_pids: int, num_xcds: int = 8) -> list[int]:
    """Default round-robin hardware mapping: pid p lands on XCD (p % num_xcds)."""
    return [p % num_xcds for p in range(num_pids)]


def swizzled_xcd_schedule(num_pids: int, num_xcds: int = 8, chunk: int = 4) -> list[int]:
    """Reorder pids so `chunk` consecutive output tiles stay on the same XCD for L2 reuse."""
    group = num_xcds * chunk
    remapped = []
    for p in range(num_pids):
        # Map linear pid -> XCD-local contiguous block
        xcd = (p // chunk) % num_xcds
        remapped.append(xcd)
    return remapped


def tpu_vmem_footprint_mb(bm: int, bn: int, bk: int, stages: int = 2) -> float:
    """Check double-buffered A, B (bf16) + C (fp32) fit comfortably inside 16 MB VMEM."""
    assert bm % 8 == 0 and bn % 128 == 0 and bk % 128 == 0, "Tiles must align to (8, 128) VREGs"
    bytes_a = stages * bm * bk * 2
    bytes_b = stages * bk * bn * 2
    bytes_c = bm * bn * 4
    return (bytes_a + bytes_b + bytes_c) / (1024 ** 2)


if __name__ == "__main__":
    print("First 16 PIDs XCD assignment (naive):   ", linear_xcd_schedule(16))
    print("First 16 PIDs XCD assignment (swizzled):", swizzled_xcd_schedule(16))
    print(f"TPU VMEM double-buffered [512, 512, 256]: {tpu_vmem_footprint_mb(512, 512, 256):.2f} MiB")
```

## Trap

**Porting NVIDIA warp assumptions (`warpSize == 32`, `num_stages=4`, or flat linear PIDs) verbatim onto AMD or TPU.**

Three portability bugs cost teams weeks of debugging:

1. **Hardcoding `32` in HIP shuffle/ballot code:** On CDNA3, `lane < 32` misses the upper half of the wavefront, corrupting reductions silently without any compiler error. Use `warpSize` (a device built-in in HIP) or `tl.constexpr`.
2. **Keeping `num_stages=4` in Triton on MI300X:** Exhausts the 64 KB LDS budget and spills or fails compilation.
3. **Treating TPU VMEM like GPU SMEM:** GPU SMEM is ~100–228 KB, so tiles are `128×64`. TPU VMEM is **16–32 MB**! Tiny `[64, 64]` tiles leave the MXU DMA-starved; TPU kernels run fastest with giant tiles (`[512, 512]` or `[1024, 512]`) streamed via `BlockSpec` double-buffering.

## Boring rule

Before writing a kernel for new silicon, write down its **four hardware numbers** on an index card:

1. **Vector/warp width** (`32` NVIDIA, `64` AMD CDNA, `8×128` TPU VREG).
2. **Matrix tile native shape** (`16×16` / `64×N×16` NVIDIA, `16×16×16` / `32×32×8` AMD MFMA, `128×128` TPU MXU).
3. **On-chip scratchpad size** (`228 KB` SMEM, `64 KB` LDS, `16–32 MB` VMEM).
4. **Cross-chiplet / cache topology** (monolithic L2 vs. 8 XCDs vs. explicit DMA with zero cache).

Size every tile, reduction, and pipeline stage to those four numbers—not to whatever worked on your last GPU.

## Try this

1. Run `arch_invariants.py` on CPU and verify the maximum double-buffered `[bm, bn, bk]` tile size that fits under a 16 MiB TPU VMEM budget while remaining divisible by `(8, 128)`.
2. Inspect [TokenSpeed — Portable Triton for Multi-Silicon](13-tokenspeed-portable-triton.md) and trace how `probe_device()` protects Triton kernels from `warpSize=64` and `64 KB LDS` mismatches on ROCm.
3. Read JAX's official Pallas FlashAttention example and note how causal masking skips DMA transfers for masked `K, V` blocks (`pl.when`) instead of masking after loading.

## Sources

- [AMD CDNA3 Architecture Whitepaper (MI300X / Wavefront64 / MFMA)](https://www.amd.com/content/dam/amd/en/documents/instinct-tech-docs/white-papers/amd-cdna-3-white-paper.pdf)
- [ROCm Triton & Composable Kernel Optimization Guides](https://rocm.docs.amd.com/en/latest/how-to/rocm-for-ai/inference-optimization/triton.html)
- [JAX Pallas & TPU Mosaic Documentation](https://jax.readthedocs.io/en/latest/pallas/tpu/index.html)
- [TokenSpeed — Portable Triton for Multi-Silicon](13-tokenspeed-portable-triton.md)
