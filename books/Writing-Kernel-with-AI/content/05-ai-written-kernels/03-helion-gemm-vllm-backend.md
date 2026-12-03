---
title: Helion GEMM as a portable vLLM linear backend
---

# Helion GEMM as a portable vLLM linear backend

Production LLM serving engines such as vLLM execute linear projections ($Y = XW^\top + b$) across wildly varying regimes: memory-bandwidth-bound decode steps ($M \in [1, 16]$), compute-bound prefill chunks ($M \in [256, 8192]$), quantized weights (FP8, INT4), and fused activations (SiLU, GELU, residual adds). Relying exclusively on vendor BLAS libraries (`cuBLASLt`, `hipBLASLt`) forces separate C++ dispatch paths per vendor and limits arbitrary epilogue fusion. **Helion**—a PyTorch-native, tile-level Python DSL that compiles to Triton—provides a single portable linear backend capable of autotuning tile schedules, epilogue fusions, and Split-K reductions across NVIDIA and AMD GPUs.

## Why Tile-Level DSLs Fit vLLM Linear Layers

In PyTorch, a linear layer with an activation or quantization scale requires either:
1. Unfused vendor calls (`cublasLtMatmul` followed by an elementwise kernel), which incurs extra HBM round-trips for the intermediate activation tensor $Y \in \mathbb{R}^{M \times N}$, or
2. Hand-written CUDA/HIP/CUTLASS templates per architecture (SM80, SM90, SM100, CDNA3).

Helion decouples **algorithmic tile semantics** from **schedule parameters**. You write explicit tile loops using `hl.tile` and `hl.dot` in Python; Helion's compiler lowers the kernel to Triton IR while automatically searching over:

- Tile sizes $(B_M, B_N, B_K)$
- Loop-order swizzling (L2-cache-friendly CTA ordering)
- Persistent kernel scheduling vs. grid-strided CTAs
- Warp counts (`num_warps`) and software pipelining depth (`num_stages`)
- Split-K reduction factors for small-$M$ decode batches

## Roofline Analysis Across vLLM Serving Regimes

Let $X \in \mathbb{R}^{M \times K}$ and $W \in \mathbb{R}^{N \times K}$ be stored in 16-bit floating point ($2\text{ bytes/element}$), producing $Y \in \mathbb{R}^{M \times N}$. The total Tensor Core work is $2MNK$ FLOPs, and the minimum HBM traffic (assuming perfect cache reuse) is $2(MK + NK + MN)$ bytes. The arithmetic intensity $I$ is:

$$
I(M, N, K) = \frac{2MNK}{2(MK + NK + MN)} = \frac{MNK}{MK + NK + MN} \;\text{FLOPs/byte}
$$

Evaluating $I$ on a typical Llama-style projection ($K = 4096, N = 14336$) on an H100 SXM5 (ridge point $I^* = \frac{989\text{ TFLOPS}}{3.35\text{ TB/s}} \approx 295.2\text{ FLOPs/byte}$):

| Serving Phase | Batch Tokens $M$ | Arithmetic Intensity $I$ (FLOPs/byte) | Roofline Regime | Optimal Schedule Strategy |
| :--- | :---: | :---: | :--- | :--- |
| Single-request decode | $1$ | $1.00$ | Strictly HBM-bound | High Split-K, vector-width weight loads |
| Small-batch decode | $16$ | $15.92$ | HBM-bound | Moderate Split-K ($S_K \in \{4, 8\}$), small $B_M = 16$ |
| Chunked prefill | $512$ | $444.8$ | Compute-bound | Large tiles ($B_M = 128, B_N = 256$), L2 swizzle |
| Large prefill | $4096$ | $1741.8$ | Strictly compute-bound | Persistent CTA + deep TMA/async pipeline |

When $M = 16$, $I \approx 15.92 \ll 295.2$. Launching a standard $128 \times 128$ output-stationary GEMM with $M=16$ underutilizes both SMs (only $\lceil 14336 / 128 \rceil = 112$ CTAs on a 132-SM H100) and Tensor Core $M$-dimensions. A portable backend must seamlessly transition from Split-K parallelism at small $M$ to large L2-swizzled tiles at large $M$.

## Implementing a Fused Helion GEMM + Epilogue Kernel

Below is a Helion kernel computing $Y = \text{SiLU}(X W^\top + b)$ in BF16 with FP32 accumulation. Notice how the epilogue (`silu` + bias) executes directly on the tile accumulator `acc` in registers before a single coalesced store to `out`:

```python
import torch
import helion
import helion.language as hl


@helion.kernel(
    # Autotune across tile sizes, loop orders, and Split-K factors
    autotune_effort="quick",
)
def helion_linear_silu(
    x: torch.Tensor,      # [M, K], bfloat16
    w: torch.Tensor,      # [N, K], bfloat16
    bias: torch.Tensor,   # [N], bfloat16
) -> torch.Tensor:
    m, k = x.shape
    n, k_w = w.shape
    assert k == k_w, f"Incompatible K dimensions: {k} vs {k_w}"

    out = torch.empty((m, n), dtype=x.dtype, device=x.device)

    for tile_m, tile_n in hl.tile([m, n]):
        acc = hl.zeros([tile_m, tile_n], dtype=torch.float32)

        for tile_k in hl.tile(k):
            a_tile = x[tile_m, tile_k]               # [B_M, B_K]
            b_tile = w[tile_n, tile_k].T             # [B_K, B_N]
            acc = hl.dot(a_tile, b_tile, acc=acc)

        # Register-resident epilogue: bias add + SiLU(z) = z * sigmoid(z)
        acc = acc + bias[tile_n].to(torch.float32)[None, :]
        sig = torch.sigmoid(acc)
        out[tile_m, tile_n] = (acc * sig).to(x.dtype)

    return out
```

### Why Fusing the Epilogue Matters

For $M = 4096, N = 14336$ in BF16, the intermediate tensor $Z = XW^\top$ occupies $4096 \times 14336 \times 2\text{ bytes} \approx 117.4\text{ MB}$, exceeding the H100's $50\text{ MB}$ L2 cache. An unfused SiLU kernel must read $117.4\text{ MB}$ from HBM and write $117.4\text{ MB}$ back ($234.8\text{ MB}$ total), adding $\approx 70\,\mu\text{s}$ of pure memory-bound latency. Register-resident fusion eliminates that entire HBM round-trip.

## Integrating into vLLM's Linear Dispatch

vLLM routes linear layers through subclasses of `LinearMethodBase` (and `CustomOp` for `torch.compile` / CUDA Graph compatibility). Integrating Helion as a portable backend requires three engineering safeguards:

1. **Shape-Bucketed Config Caching**: Autotuning must never run on the hot serving path. Offline calibration populates a JSON/Python config table keyed by `(gpu_arch, M_bucket, N, K, dtype)`, where `M_bucket` rounds $M$ up to powers of two or fixed bins (`[1, 4, 16, 64, 256, 1024, 4096]`).
2. **CUDA Graph Safety**: vLLM captures decode graphs with static tensor addresses and zero host-side allocations or Python-to-GPU synchronizations. Helion's compiled Triton launcher must be invoked with pre-bound configs so `helion_linear_silu` executes purely as a `cuLaunchKernel` / `hipModuleLaunchKernel` call.
3. **Contiguity & Alignment Guards**: When LoRA adapters or tensor-parallel slices produce non-contiguous `w` or odd $K$, fall back cleanly or pad to the minimum Tensor Core alignment ($K \bmod 16 = 0$).

```python
import torch
from vllm.model_executor.layers.linear import LinearMethodBase


def _bucket_m(m: int) -> int:
    for b in (1, 4, 16, 64, 256, 1024, 4096):
        if m <= b:
            return b
    return 4096


class HelionLinearMethod(LinearMethodBase):
    """Portable vLLM linear backend backed by pre-tuned Helion kernels."""

    def __init__(self, config_registry: dict) -> None:
        self.config_registry = config_registry

    def create_weights(
        self,
        layer: torch.nn.Module,
        input_size_per_partition: int,
        output_partition_sizes: list[int],
        input_size: int,
        output_size: int,
        params_dtype: torch.dtype,
        **extra_weight_attrs,
    ) -> None:
        total_out = sum(output_partition_sizes)
        weight = torch.nn.Parameter(
            torch.empty(total_out, input_size_per_partition, dtype=params_dtype),
            requires_grad=False,
        )
        layer.register_parameter("weight", weight)

    def apply(
        self,
        layer: torch.nn.Module,
        x: torch.Tensor,
        bias: torch.Tensor | None = None,
    ) -> torch.Tensor:
        orig_shape = x.shape
        x_2d = x.reshape(-1, orig_shape[-1])
        m, k = x_2d.shape
        n = layer.weight.shape[0]

        if bias is None:
            bias = torch.zeros(n, dtype=x.dtype, device=x.device)

        # Dispatch using pre-tuned static config for CUDA Graph safety
        key = (torch.cuda.get_device_name(x.device), _bucket_m(m), n, k, x.dtype)
        cfg = self.config_registry.get(key)
        if cfg is not None and k % 16 == 0:
            out = helion_linear_silu.bind_config(cfg)(x_2d, layer.weight, bias)
        else:
            # Safe fallback for uncalibrated shapes
            out = torch.nn.functional.silu(torch.nn.functional.linear(x_2d, layer.weight, bias))

        return out.reshape(*orig_shape[:-1], n)
```

> [!WARNING]
> Never allow runtime autotuning inside vLLM's `apply()` during CUDA Graph capture. Triton/Helion autotuning benchmarks multiple kernel variants per call, which triggers host synchronization and immediately invalidates CUDA Graph capture.

## Portability Trade-offs: Helion vs. Hand-Tuned CUTLASS/CK

| Dimension | Helion (via Triton) | Hand-Tuned CUTLASS / Composable Kernel |
| :--- | :--- | :--- |
| **Cross-vendor portability** | Single Python source targets NVIDIA & AMD | Separate C++ templates per vendor & arch |
| **Epilogue fusion effort** | 3–5 lines of Python in register accumulator | Complex template metaprogramming traits |
| **Peak Hopper/Blackwell utilization** | Typically $82\%\text{--}93\%$ of cuBLASLt | $95\%\text{--}100\%$ (manual `wgmma` / `tcgen05` warp-spec) |
| **Compile latency** | Sub-second per config (cached) | Minutes for full C++ template instantiation |

For custom fused linear layers, MoE gated projections, and rapid multi-vendor bring-up in vLLM, Helion captures the vast majority of hardware performance with a fraction of the maintenance surface.
