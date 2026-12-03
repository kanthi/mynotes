---
title: TokenSpeed — Portable Triton for Multi-Silicon
---

# TokenSpeed — Portable Triton for Multi-Silicon

Production AI infrastructure in 2025–2026 routinely spans heterogeneous silicon: NVIDIA Hopper/Blackwell (CUDA/PTX), AMD Instinct MI300X/MI325X (ROCm/AMDGPU), and custom accelerators. Triton compiles the same Python AST to both PTX and AMDGPU LLVM IR, providing functional portability out of the box. However, functional portability is not *performance portability*: a Triton GEMM or fused attention kernel tuned for NVIDIA H100 frequently runs at 40%–60% of peak efficiency on AMD MI300X because the two architectures diverge on wavefront width, shared-memory capacity, matrix-core instruction shapes, L2 chiplet topology, and FP8 encoding. **TokenSpeed** addresses this by encoding target-aware tiling, chiplet-aware CTA swizzling, and dialect-safe numerics inside portable Triton kernels.

## Hardware Divergences Across Silicon

Writing a single kernel that saturates both NVIDIA Hopper (SM90) and AMD CDNA3 (MI300X) requires accounting for five structural differences:

| Architectural Property | NVIDIA H100 SXM (SM90) | AMD MI300X (CDNA3) | Kernel Impact |
| :--- | :--- | :--- | :--- |
| **Execution unit width** | 32-thread warp | 64-thread wavefront | `num_warps=4` = 128 threads (NV) vs 256 threads (AMD) |
| **Shared memory (SMEM / LDS)** | Up to 228 KB / SM | 64 KB LDS / CU | High `num_stages` ($3$–$5$) spills or fails on AMD ($2$ max) |
| **Matrix instruction** | `wgmma` ($64 \times N \times 16$) | `v_mfma` ($16 \times 16 \times 16$ or $32 \times 32 \times 8$) | Requires `matrix_instr_nonkdim` hint on AMD |
| **L2 cache topology** | Monolithic shared L2 (50 MB) | 8 XCD chiplets, 4 MB L2 per XCD | Monolithic 2D swizzle causes cross-XCD traffic on AMD |
| **FP8 E4M3 format** | `torch.float8_e4m3fn` (bias = 7) | `torch.float8_e4m3fnuz` (bias = 8, `-0` is NaN) | Scale factor differs by $2\times$ unless normalized |

### Wavefront Width and Occupancy

Because an AMD wavefront has 64 lanes instead of 32, launching a Triton kernel with `num_warps=8` allocates 512 threads per CTA on MI300X versus 256 threads on H100. If each thread holds 64 VGPRs (vector general-purpose registers), 512 threads consume $32,768$ VGPRs per SIMD group, halving occupancy or triggering register spills. Portable autotune configs must scale `num_warps` inversely with wavefront size—typically `num_warps` $\in \{4, 8\}$ on NVIDIA and $\{2, 4\}$ on AMD—and expose AMD-specific compiler hints (`waves_per_eu=2`, `matrix_instr_nonkdim=16` or `32`) only when targeting HIP.

### The 64 KB LDS Ceiling

On H100, software pipelining a `(128, 128, 64)` `bf16` GEMM with `num_stages=4` uses:

$$4 \times (128 \cdot 64 + 64 \cdot 128) \times 2\text{ B} = 131,072\text{ B} = 128\text{ KB}$$

This fits comfortably inside H100's 228 KB SMEM, overlapping global loads with `wgmma`. On MI300X, 128 KB exceeds the 64 KB LDS limit per CU, causing compilation failure or forced occupancy collapse. Portable configs cap AMD stages at `num_stages=2` (or `num_stages=1` with `BLOCK_K=32`) and compensate with higher `waves_per_eu` to hide HBM3 latency via warp-level multithreading rather than deep SMEM buffering.

## Target-Aware Autotuning in Triton

Rather than maintaining two separate kernel files, TokenSpeed queries the active Triton target at import time and builds a backend-specific `@triton.autotune` configuration list:

```python
import torch
import triton
import triton.language as tl


def is_hip() -> bool:
    return torch.version.hip is not None


def get_gemm_configs():
    if is_hip():
        return [
            triton.Config(
                {
                    "BLOCK_M": 128, "BLOCK_N": 128, "BLOCK_K": 32,
                    "GROUP_SIZE_M": 8, "waves_per_eu": 2, "matrix_instr_nonkdim": 16,
                },
                num_stages=2, num_warps=4,
            ),
            triton.Config(
                {
                    "BLOCK_M": 256, "BLOCK_N": 128, "BLOCK_K": 32,
                    "GROUP_SIZE_M": 8, "waves_per_eu": 2, "matrix_instr_nonkdim": 32,
                },
                num_stages=2, num_warps=4,
            ),
        ]
    return [
        triton.Config(
            {"BLOCK_M": 128, "BLOCK_N": 256, "BLOCK_K": 64, "GROUP_SIZE_M": 8},
            num_stages=3, num_warps=8,
        ),
        triton.Config(
            {"BLOCK_M": 128, "BLOCK_N": 128, "BLOCK_K": 64, "GROUP_SIZE_M": 8},
            num_stages=4, num_warps=4,
        ),
    ]
```

> [!TIP]
> Never pass `waves_per_eu` or `matrix_instr_nonkdim` into a CUDA `triton.Config`—older Triton CUDA backends reject unknown AMDGPU backend kwargs during compilation. Always branch config generation on `is_hip()` or `triton.runtime.driver.active.get_current_target().backend == "hip"`.

## Chiplet-Aware CTA Swizzling (XCD vs Monolithic L2)

In a GEMM $C = A B$, grouping CTAs into $G \times N_{\text{blocks}}$ vertical stripes (`GROUP_SIZE_M`) improves L2 cache hit rates because adjacent CTAs reuse the same $A$-rows and $B$-columns. On a monolithic GPU like H100, CTAs are dispatched roughly in `pid` order across SMs sharing one unified L2.

On MI300X, hardware dispatches workgroups round-robin across $X = 8$ XCD chiplets: `pid = 0` goes to XCD 0, `pid = 1` to XCD 1, ..., `pid = 8` back to XCD 0. If a naive 2D swizzle assigns adjacent `pid`s to the *same* output tile neighborhood, consecutive `pid`s land on *different* XCDs and miss each other's 4 MB L2 caches!

To restore L2 locality on chiplet GPUs, TokenSpeed remaps `pid` so that consecutive workgroups on the *same* XCD (`pid % XCD_COUNT`) receive adjacent output tiles:

```python
@triton.jit
def map_pid_to_tile(
    pid,
    num_pid_m,
    num_pid_n,
    GROUP_SIZE_M: tl.constexpr,
    XCD_COUNT: tl.constexpr,  # 1 on NVIDIA monolithic L2; 8 on MI300X
):
    if XCD_COUNT > 1:
        # Regroup pids so consecutive waves on the same XCD share L2 tiles
        total_pids = num_pid_m * num_pid_n
        pids_per_xcd = (total_pids + XCD_COUNT - 1) // XCD_COUNT
        xcd_id = pid % XCD_COUNT
        local_pid = pid // XCD_COUNT
        swizzled_pid = xcd_id * pids_per_xcd + local_pid
        # Clamp for tail waves when total_pids is not divisible by XCD_COUNT
        pid = tl.where(swizzled_pid < total_pids, swizzled_pid, pid)

    num_pid_in_group = GROUP_SIZE_M * num_pid_n
    group_id = pid // num_pid_in_group
    first_pid_m = group_id * GROUP_SIZE_M
    group_size_m = tl.minimum(num_pid_m - first_pid_m, GROUP_SIZE_M)
    pid_m = first_pid_m + ((pid % num_pid_in_group) % group_size_m)
    pid_n = (pid % num_pid_in_group) // group_size_m
    return pid_m, pid_n
```

This single `XCD_COUNT: tl.constexpr` parameter compiles away completely (`if XCD_COUNT > 1` is dead-code eliminated at compile time) on NVIDIA while boosting MI300X L2 hit rates on large GEMMs by $15\%$–$25\%$.

## Portable FP8 and Quantized Matmul

When running FP8 (`W8A8`) inference across both vendors, MI300X's `float8_e4m3fnuz` has an exponent bias of 8 (range $[-240, 240]$) whereas H100's `float8_e4m3fn` has an exponent bias of 7 (range $[-448, 448]$). Treating raw `uint8` bit patterns identically across both chips produces a silent $2\times$ scaling error.

Portable kernels resolve this at weight-loading or scale-calibration time by folding the bias ratio into the per-tensor or per-channel dequantization scale:

$$\text{scale}_{\text{fnuz}} = 2.0 \times \text{scale}_{\text{fn}}$$

Inside the Triton kernel, `tl.dot(a, b, acc)` consumes whatever native FP8 dtype (`tl.float8e4nv` on NVIDIA, `tl.float8e4b8` on AMD CDNA3) the pointer carries, accumulates in `tl.float32`, and applies `acc * scale_a[:, None] * scale_b[None, :]` in the epilogue—yielding identical numerical outputs and peak tensor/matrix core throughput across both architectures.
