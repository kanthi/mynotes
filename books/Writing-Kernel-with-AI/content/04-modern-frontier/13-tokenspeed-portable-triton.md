---
title: TokenSpeed — Portable Triton for Multi-Silicon
---

# TokenSpeed — Portable Triton for Multi-Silicon

## Thesis

**Portable Triton** ("write one `@triton.jit` kernel, ship across NVIDIA, AMD, and emerging accelerators") solves a real engineering bottleneck: maintaining separate CUDA, HIP, and SYCL forks of every fused RMSNorm, RoPE, KV-cache update, and quantized GEMV kernel slows model bring-up to a crawl. Yet naive portability produces **"write once, slow everywhere"** kernels: a `BLOCK_N=128, num_warps=4, num_stages=3` schedule tuned for an NVIDIA H100 (warp size 32, 228 KB SMEM, TMA) can spill registers, under-occupy CUs, or mis-size vector loads on an AMD MI300X (wavefront 64, 64 KB LDS, `waves_per_eu`).

The production pattern—exemplified by TokenSpeed-style multi-silicon runtime stacks, vLLM's unified Triton ops, and FlagGems—is **portable kernel semantics + device-aware schedule specialization + a mandatory vendor escape hatch**. One Triton source implements the math, a capability probe selects architecture-valid autotune configs and alignment hints, and a bake-off harness decides per `(op, shape, dtype, silicon)` whether Triton wins or delegates to cuBLAS / hipBLASLt / FlashAttention.

## Mental model

```text
  Single @triton.jit kernel (math & memory semantics)
          │
          ▼
  DeviceCapabilityProbe (vendor, arch, warp/wave size, SMEM/LDS, FP8 support)
          │
          ├──► NVIDIA (SM80/90/100): warp=32, num_stages=3..5, TMA/tensor-core dots
          ├──► AMD CDNA3 (gfx942):   wave=64, num_stages=2, waves_per_eu=2, LDS fit
          └──► CPU / Simulator:      TRITON_INTERPRET=1 correctness reference
          │
          ▼
  Bake-off Router (correctness gate + tokens/s vs vendor lib) ──► ship Triton or fallback
```

| Layer | What stays identical across silicon | What must specialize per device |
| :--- | :--- | :--- |
| **Algorithmic math** | Online softmax, RMSNorm variance, RoPE rotation, dequant formula | Accumulation dtype (`fp32` vs native `bf16`/`fp8` dot support) |
| **Tile & warp schedule** | Logical `(pid_m, pid_n)` decomposition | `BLOCK_M/N/K`, `num_warps` (threads = `num_warps * warp_size`), `num_stages` |
| **Memory hints** | `tl.load(..., mask=..., other=0.0)` | `tl.max_contiguous`, `tl.multiple_of`, cache modifiers (`.ca`/`.cg` vs CDNA non-temporal) |
| **Dispatch** | Unified Python / `torch.library` op contract | Bake-off table routing tiny/fused shapes to Triton, huge GEMMs to cuBLAS/hipBLASLt |

## Worked examples

### 1. Probing device capabilities without guessing

Before launching or autotuning a portable Triton kernel, probe the runtime hardware once and cache a `DeviceSpec`. Notice the critical trap: on ROCm, PyTorch still exposes `torch.cuda.*` APIs, so you distinguish AMD from NVIDIA via `torch.version.hip` and `props.gcnArchName` rather than `torch.cuda.is_available()`.

```python
# device_probe.py — Portable capability probing across NVIDIA, AMD ROCm, and CPU interpret mode
from dataclasses import dataclass
import os
import torch


@dataclass(frozen=True)
class DeviceSpec:
    backend: str          # "cuda", "hip", "xpu", or "cpu-interpret"
    arch: str             # e.g., "sm_90", "gfx942", "interpret"
    warp_size: int        # 32 on NVIDIA, 64 on AMD CDNA, 32 simulated on CPU
    max_smem_bytes: int   # 228 KB (H100), 64 KB (MI300X LDS), etc.
    sm_count: int
    has_fp8: bool
    has_tma: bool


def probe_device(device: torch.device | str = "cuda") -> DeviceSpec:
    dev = torch.device(device) if isinstance(device, str) else device

    if dev.type == "cpu" or not torch.cuda.is_available():
        return DeviceSpec(
            backend="cpu-interpret",
            arch="interpret",
            warp_size=32,
            max_smem_bytes=64 * 1024,
            sm_count=1,
            has_fp8=False,
            has_tma=False,
        )

    idx = dev.index if dev.index is not None else torch.cuda.current_device()
    props = torch.cuda.get_device_properties(idx)

    # PyTorch on ROCm sets torch.version.hip (e.g. "6.2.41133-...") and leaves torch.version.cuda as None
    if getattr(torch.version, "hip", None) is not None:
        gcn_arch = getattr(props, "gcnArchName", "gfx90a")
        is_cdna3 = "gfx942" in gcn_arch or "gfx95" in gcn_arch
        return DeviceSpec(
            backend="hip",
            arch=gcn_arch.split(":")[0],
            warp_size=getattr(props, "warp_size", 64),
            max_smem_bytes=props.shared_memory_per_block,
            sm_count=props.multi_processor_count,
            has_fp8=is_cdna3,
            has_tma=False,
        )

    cc = props.major * 10 + props.minor
    return DeviceSpec(
        backend="cuda",
        arch=f"sm_{cc}",
        warp_size=props.warp_size,
        max_smem_bytes=props.shared_memory_per_block,
        sm_count=props.multi_processor_count,
        has_fp8=(cc >= 89),
        has_tma=(cc >= 90),
    )


def default_autotune_space(spec: DeviceSpec) -> list[dict]:
    """Return architecture-safe Triton config dicts avoiding invalid SMEM/thread counts."""
    if spec.backend == "hip":
        # Wavefront=64 means num_warps=4 already launches 256 threads/CTA.
        # Keep num_stages <= 2 so 64 KB LDS is not exhausted by deep software pipelining.
        return [
            {"BLOCK_N": 1024, "num_warps": 4, "num_stages": 1},
            {"BLOCK_N": 2048, "num_warps": 4, "num_stages": 2},
            {"BLOCK_N": 4096, "num_warps": 8, "num_stages": 2},
        ]
    if spec.backend == "cuda" and spec.arch in ("sm_90", "sm_100"):
        return [
            {"BLOCK_N": 1024, "num_warps": 4, "num_stages": 3},
            {"BLOCK_N": 2048, "num_warps": 8, "num_stages": 4},
            {"BLOCK_N": 4096, "num_warps": 8, "num_stages": 4},
        ]
    return [
        {"BLOCK_N": 1024, "num_warps": 4, "num_stages": 2},
        {"BLOCK_N": 2048, "num_warps": 8, "num_stages": 2},
    ]
```

> [!IMPORTANT]
> **`num_warps` does not mean the same thread count everywhere**
>
> On NVIDIA CUDA, `num_warps=8` launches $8 \times 32 = 256$ threads per CTA. On AMD CDNA3 (MI300X), the hardware wavefront is 64 lanes, so `num_warps=8` launches $8 \times 64 = 512$ threads per workgroup and `num_warps=16` hits the 1024-thread workgroup limit immediately. Always parameterize `num_warps` from `DeviceSpec.warp_size` rather than hardcoding NVIDIA schedules.

### 2. Portable fused residual-add + RMSNorm in Triton

In LLM decoding and prefill, fusing `x = residual + hidden` with `RMSNorm(x) * weight` eliminates an entire HBM round-trip of the `[M, N]` activation tensor. Writing it in Triton makes it portable across CUDA, ROCm, and `TRITON_INTERPRET=1` CPU simulation while keeping strict `fp32` variance accumulation.

```python
# portable_rmsnorm.py — Single-source fused residual + RMSNorm across CUDA, ROCm, and CPU interpret
import os
import torch
import triton
import triton.language as tl


@triton.jit
def _fused_add_rmsnorm_kernel(
    x_ptr,
    res_ptr,
    w_ptr,
    y_ptr,
    stride_x,
    stride_res,
    stride_y,
    N,
    eps,
    HAS_RESIDUAL: tl.constexpr,
    BLOCK_N: tl.constexpr,
):
    row = tl.program_id(0)
    x_row = x_ptr + row * stride_x
    y_row = y_ptr + row * stride_y

    # Accumulate sum-of-squares in fp32 even when activations are bf16/fp16/fp8.
    acc_sq = tl.zeros([BLOCK_N], dtype=tl.float32)

    for col_start in range(0, N, BLOCK_N):
        cols = col_start + tl.arange(0, BLOCK_N)
        mask = cols < N
        x = tl.load(x_row + cols, mask=mask, other=0.0).to(tl.float32)
        if HAS_RESIDUAL:
            res_row = res_ptr + row * stride_res
            r = tl.load(res_row + cols, mask=mask, other=0.0).to(tl.float32)
            x = x + r
            # Store updated residual in-place so the next transformer block sees x + r.
            tl.store(res_row + cols, x.to(res_ptr.dtype.element_ty), mask=mask)
        acc_sq += x * x

    mean_sq = tl.sum(acc_sq, axis=0) / N
    rstd = tl.math.rsqrt(mean_sq + eps)

    # Pass 2: if N <= BLOCK_N (common: hidden_dim <= 8192), keep x in registers in a specialized variant;
    # this general loop handles arbitrarily large N without exceeding register/SMEM budgets on any silicon.
    for col_start in range(0, N, BLOCK_N):
        cols = col_start + tl.arange(0, BLOCK_N)
        mask = cols < N
        if HAS_RESIDUAL:
            src_row = res_ptr + row * stride_res
        else:
            src_row = x_row
        x = tl.load(src_row + cols, mask=mask, other=0.0).to(tl.float32)
        w = tl.load(w_ptr + cols, mask=mask, other=0.0).to(tl.float32)
        out = (x * rstd) * w
        tl.store(y_row + cols, out.to(y_ptr.dtype.element_ty), mask=mask)


def fused_add_rmsnorm(
    x: torch.Tensor,
    weight: torch.Tensor,
    residual: torch.Tensor | None = None,
    eps: float = 1e-6,
    block_n: int = 1024,
    num_warps: int = 4,
) -> tuple[torch.Tensor, torch.Tensor | None]:
    assert x.ndim == 2 and weight.shape == (x.shape[1],)
    M, N = x.shape
    y = torch.empty_like(x)
    res_stride = residual.stride(0) if residual is not None else 0

    _fused_add_rmsnorm_kernel[(M,)](
        x,
        residual if residual is not None else x,
        weight,
        y,
        x.stride(0),
        res_stride,
        y.stride(0),
        N,
        eps,
        HAS_RESIDUAL=(residual is not None),
        BLOCK_N=block_n,
        num_warps=num_warps,
    )
    return y, residual
```

Notice two subtle portability choices in `_fused_add_rmsnorm_kernel`:

1. **Two-pass vs. single-pass register residency.** Keeping an entire row in registers gives 1-pass speed when `N <= 8192` on NVIDIA H100 (256 KB register file per SM), but spills heavily on smaller register files or huge `N = 16384`. Production portable kernels dispatch a **single-pass register-resident specialization** when `N <= BLOCK_N` and fall back to the **two-pass L2-cached loop** above for larger `N`.
2. **Backend-neutral math.** Using `tl.math.rsqrt` instead of `1.0 / tl.sqrt(...)` lowers to the single hardware reciprocal-square-root instruction on both NVIDIA (`MUFU.RSQ`) and AMD (`v_rsq_f32`), while avoiding extra division latency.

### 3. Multi-silicon bake-off and escape-hatch harness

Portability without measurement is wishful thinking. Before replacing a vendor kernel (cuDNN/Apex/AITER/FlashInfer) with a portable Triton kernel, run a **bake-off harness** across your exact shape matrix `(M, N, dtype)` on every target device, gate on numerical accuracy, and automatically install an escape hatch when a vendor library wins.

```python
# bakeoff.py — Correctness gate + tokens/s bake-off + runtime escape hatch
from dataclasses import dataclass
from typing import Callable
import time
import torch

from device_probe import DeviceSpec, probe_device


@dataclass
class BakeoffRow:
    arch: str
    shape: tuple[int, int]
    dtype: str
    max_abs_err: float
    triton_us: float
    baseline_us: float
    winner: str


def reference_add_rmsnorm(
    x: torch.Tensor,
    weight: torch.Tensor,
    residual: torch.Tensor | None,
    eps: float = 1e-6,
) -> tuple[torch.Tensor, torch.Tensor | None]:
    x_fp32 = x.float()
    if residual is not None:
        x_fp32 = x_fp32 + residual.float()
        res_out = x_fp32.to(residual.dtype)
    else:
        res_out = None
    var = x_fp32.pow(2).mean(dim=-1, keepdim=True)
    y = (x_fp32 * torch.rsqrt(var + eps) * weight.float()).to(x.dtype)
    return y, res_out


def time_op(fn: Callable, warmup: int = 10, iters: int = 50) -> float:
    """Return median latency in microseconds using CUDA events when on GPU."""
    if torch.cuda.is_available():
        for _ in range(warmup):
            fn()
        torch.cuda.synchronize()
        times = []
        for _ in range(iters):
            start = torch.cuda.Event(enable_timing=True)
            end = torch.cuda.Event(enable_timing=True)
            start.record()
            fn()
            end.record()
            torch.cuda.synchronize()
            times.append(start.elapsed_time(end) * 1e3)  # ms -> us
        times.sort()
        return times[len(times) // 2]

    # CPU fallback timing (useful only for smoke-testing harness logic)
    for _ in range(2):
        fn()
    t0 = time.perf_counter()
    for _ in range(5):
        fn()
    return (time.perf_counter() - t0) / 5 * 1e6


def run_bakeoff(triton_fn: Callable, shapes: list[tuple[int, int]], dtype: torch.dtype) -> list[BakeoffRow]:
    spec: DeviceSpec = probe_device("cuda" if torch.cuda.is_available() else "cpu")
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    rows: list[BakeoffRow] = []
    tol = 1e-2 if dtype in (torch.float16, torch.bfloat16) else 1e-5

    for M, N in shapes:
        x = torch.randn(M, N, device=dev, dtype=dtype)
        w = torch.ones(N, device=dev, dtype=dtype)
        r_ref = torch.randn(M, N, device=dev, dtype=dtype)
        r_tri = r_ref.clone()

        y_ref, _ = reference_add_rmsnorm(x, w, r_ref.clone())
        y_tri, _ = triton_fn(x, w, r_tri.clone())
        err = (y_ref.float() - y_tri.float()).abs().max().item()
        assert err <= tol, f"Correctness failed on {spec.arch} for {(M, N)}: max_err={err}"

        tri_us = time_op(lambda: triton_fn(x, w, r_tri.clone()))
        base_us = time_op(lambda: reference_add_rmsnorm(x, w, r_ref.clone()))
        winner = "triton" if tri_us <= base_us else "vendor/torch"
        rows.append(BakeoffRow(spec.arch, (M, N), str(dtype), err, tri_us, base_us, winner))

    return rows
```

In production serving engines (such as vLLM or SGLang), the output of `run_bakeoff` becomes a **per-silicon dispatch table**:

- Memory-bound fused ops (`RMSNorm`, `RoPE`, `SwiGLU`, `SiluAndMul`, KV-cache copy/quant) almost always route to **portable Triton** across NVIDIA and AMD because kernel launch fusion eliminates HBM round-trips and vendor BLAS libraries do not cover custom fusions.
- Compute-bound large GEMMs (`M >= 128` prefill projections) and peak-throughput FlashAttention almost always route to the **escape hatch** (`cuBLASLt` / `DeepGEMM` / `FA3` on NVIDIA; `hipBLASLt` / `AITER` / `Composable Kernel` on AMD), unless a portable Triton kernel beats them on the bake-off matrix for your specific model dimensions.

## Trap

**Rewriting production vendor kernels in portable Triton before running a bake-off—and caching autotuned schedules globally across GPUs.**

Two failures happen repeatedly when teams adopt portable Triton:

1. **Premature replacement:** A team rewrites a `cuBLASLt` FP8 GEMM or `FlashAttention-3` kernel into a single Triton file for "multi-vendor cleanliness", only to lose 25–40% tokens/s on H100 because Triton cannot express Hopper warp-group `wgmma` ping-pong or TMA multicast as tightly as hand-tuned CUTLASS/CuTe. Keep the vendor escape hatch per `(arch, op, shape)`.
2. **Stale or un-keyed autotune caches:** Saving `@triton.autotune` JSON results without keying on `DeviceSpec.arch` (e.g., `sm_90` vs `gfx942` vs `sm_80`) causes a cluster running heterogeneous nodes to load an H100 tile config onto an L40S or MI300X, triggering shared-memory out-of-bounds or catastrophic register spills.

## Boring rule

Adopt a portable Triton kernel in production **only after it passes a four-part CI gate on every target silicon in your fleet**:

1. **Numerical parity** against an `fp32` PyTorch reference across edge shapes (non-power-of-two `N`, `M=1` decode, `M=8192` prefill, masked padding).
2. **Tokens/s parity or win** (within 95% or faster than the incumbent vendor kernel on each target GPU).
3. **Zero register spills and bounded SMEM/LDS** verified at compile time (`kernel.n_spills == 0`, `shared <= spec.max_smem_bytes`).
4. **Explicit escape-hatch routing** so any `(arch, shape)` where the vendor library wins stays on the vendor library with zero code churn.

## Try this

1. Run `device_probe.py` and `portable_rmsnorm.py` with `TRITON_INTERPRET=1` on CPU (or directly on CUDA / ROCm GPUs) to verify `max_abs_err <= 1e-5` in `fp32` and `<= 1e-2` in `bf16` across `N in (768, 3072, 4096, 5120, 8192)` and non-power-of-two `N = 3584`.
2. Add a single-pass specialization (`if N <= BLOCK_N`) to `_fused_add_rmsnorm_kernel` and measure HBM traffic reduction via `ncu` (NVIDIA) or `rocprofv3` (AMD).
3. Sketch your fleet CI matrix as `ops × (decode M=1..32, prefill M=512..4096) × (bf16, fp8) × (H100, B200, MI300X)`, and mark which cells use portable Triton vs. vendor escape hatches.

## Sources

- [OpenAI Triton Language & Compiler Documentation](https://triton-lang.org/main/index.html)
- [ROCm Triton Documentation (AMD CDNA3 / Wavefront64 tuning)](https://rocm.docs.amd.com/en/latest/how-to/rocm-for-ai/inference-optimization/triton.html)
- [FlagGems: General-purpose Triton Operator Library across Multi-Backend AI Chips](https://github.com/FlagOpen/FlagGems)
- [vLLM Custom & Triton Kernels Architecture](https://docs.vllm.ai/en/latest/design/kernel_library/)
