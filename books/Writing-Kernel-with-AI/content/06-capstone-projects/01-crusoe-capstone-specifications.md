---
title: Crusoe Capstone Specifications & Problem Tracks
---

# Crusoe Capstone Specifications & Problem Tracks

The capstone projects validate end-to-end GPU kernel engineering on modern datacenter hardware (H100 / H200 / B200 nodes such as Crusoe Cloud GPU instances). Every track requires both a **correct, sanitizer-clean implementation** and a **quantitative performance proof** grounded in roofline analysis and Nsight Compute (`ncu`) telemetry.

## Universal Evaluation Contract

All four tracks are graded against a uniform verification and benchmarking contract:

1. **Numerical Correctness**: Outputs must match an FP64 reference oracle across aligned, prime/unaligned, and edge-case shapes ($M=1$, $K$ not divisible by tile size, non-contiguous batch strides) within calibrated tolerances:
   - FP16 / BF16: `rtol=1e-2, atol=1e-2` (FP32 accumulation mandatory).
   - FP8 (E4M3 / E5M2): `rtol=3e-2, atol=2e-2` against FP64 quantized-dequantized reference.
2. **Memory & Synchronization Safety**: Zero errors under:
   ```bash
   compute-sanitizer --tool memcheck,racecheck,initcheck,synccheck python3 test_capstone.py
   ```
3. **Cold-Cache Benchmarking**: Latency must be measured on the active CUDA stream with L2 cache flushing ($\ge 2.5 \times C_{\text{L2}}$ buffer cleared between iterations) over $N \ge 30$ iterations, reporting median latency and IQR/median $< 0.05$.
4. **Hardware Telemetry Report**: Each submission must include an `ncu` summary showing SM throughput, DRAM throughput, achieved arithmetic intensity $I$, and top warp-stall reasons.

## Problem Tracks

### Track A: Fused Quantized GEMM + Epilogue (W4A16 or FP8 Block-Scaled)

- **Operator Specification**: Compute $Y = \phi\big(X \cdot \text{dequant}(W_q, S)^\top + b\big)$ where $X \in \mathbb{R}^{M \times K}$ is BF16/FP16 (or FP8), $W_q \in \mathbb{Z}_4^{N \times K}$ (packed INT4) or FP8 with group/block scales $S$ (group size $g = 128$), and $\phi \in \{\text{Identity}, \text{SiLU}, \text{GELU}\}$.
- **Target Hardware Bottleneck**:
  - Decode ($M \in [1, 16]$): HBM-bandwidth bound on packed weights $W_q$. Requires vectorized 128-bit loads (`uint4`), fast register-level bit-unpacking (avoiding `int2float` bottlenecks via PTX `lop3` / Marlin-style layout), and Split-K reduction.
  - Prefill ($M \in [256, 4096]$): Compute-bound on Tensor Cores. Requires hiding dequantization latency inside `cp.async` / TMA pipelines.
- **Target KPI**: $\ge 1.35\times$ geometric-mean speedup over unfused PyTorch (`dequant` + `torch.matmul` + `silu`) and $\ge 80\%$ of theoretical HBM roofline at $M \in \{1, 8\}$.

### Track B: Variable-Length / Paged FlashAttention Kernel

- **Operator Specification**: Causal multi-head or grouped-query attention (GQA, e.g., $H_q = 32, H_{kv} = 8, d = 128$) supporting either:
  - Jagged variable-length batches via `cu_seqlens_q` / `cu_seqlens_k`, or
  - Paged KV-cache lookup via `block_table` ($B_{\text{page}} \in \{16, 64\}$).
- **Mathematical Core**: Online softmax rescaling per query tile without materializing the $O(L^2)$ attention score matrix in HBM:
  $$
  m^{(j)} = \max\big(m^{(j-1)}, \text{rowmax}(S^{(j)})\big), \quad \ell^{(j)} = e^{m^{(j-1)} - m^{(j)}}\ell^{(j-1)} + \text{rowsum}\big(e^{S^{(j)} - m^{(j)}}\big)
  $$
- **Target KPI**: $\ge 85\%$ of HBM bandwidth in decode ($L_q = 1, L_{kv} \in [512, 32768]$) using Split-KV (`FlashDecoding`), and $\ge 70\%$ of Tensor Core peak in causal prefill ($L_q = L_{kv} = 8192$).

### Track C: Fused MoE Dispatch, Grouped GEMM & Combine

- **Operator Specification**: Given token activations $X \in \mathbb{R}^{T \times d}$ and Top-$K$ router outputs $(\text{indices} \in \mathbb{Z}^{T \times K}, \text{weights} \in \mathbb{R}^{T \times K})$ across $E \in \{8, 64, 128\}$ experts:
  1. Permute tokens into expert-contiguous order without host-device synchronization (`cudaStreamSynchronize` forbidden).
  2. Execute variable-size grouped GEMM across all active experts in a single persistent kernel launch.
  3. Apply Top-$K$ weighted scatter-add combine back to $[T, d]$.
- **Target Hardware Bottleneck**: Tail-tile underutilization when expert token counts $T_e$ vary from $0$ to $512$, and atomic contention during combine.
- **Target KPI**: $\ge 1.5\times$ speedup over sequential per-expert `torch.matmul` loops at $T = 1024, E = 64, K = 8$, with zero host-side `.item()` or `nonzero()` sync points.

### Track D: Autonomous Agent + Profiler Loop for Unseen Operator Graphs

- **Operator Specification**: Build a self-contained closed-loop kernel synthesis pipeline (Specification $\to$ Hardware-Guided LLM Agent $\to$ Anti-Reward-Hacking Verifier $\to$ `ncu` Feedback Synthesizer $\to$ Candidate Archive) and evaluate it on 3 held-out fused operator graphs:
  1. `RMSNorm + RoPE` (fused rotary embedding)
  2. `SwiGLU` ($(\text{SiLU}(X W_1) \odot (X W_3))$)
  3. `Fused Cross-Entropy Loss` (online log-sum-exp without materializing $[B, V]$ logits in FP32)
- **Target KPI**: Automated synthesis must achieve $\ge 1.25\times$ geometric-mean speedup over `torch.compile(mode="max-autotune")` across all 3 held-out tasks with $0\%$ reward-hacking false positives.

## Submission Verification Script

Every capstone repository must pass an automated acceptance script structured as follows:

```python
import time
import torch


def run_capstone_gate(
    kernel_fn,
    ref_fp64_fn,
    shape_sweep: list[tuple],
    make_inputs_fn,
    rtol: float = 1e-2,
    atol: float = 1e-2,
    l2_flush_mb: int = 128,
) -> dict[str, float]:
    """Standard numerical and cold-cache performance gate for all tracks."""
    device = torch.device("cuda")
    flush_buf = torch.empty((l2_flush_mb * 1024 * 1024) // 4, dtype=torch.int32, device=device)
    results = {}

    for shape in shape_sweep:
        inputs = make_inputs_fn(shape, device)
        out = kernel_fn(*inputs)
        ref = ref_fp64_fn(*[t.double() if t.is_floating_point() else t for t in inputs]).to(out.dtype)

        if not torch.allclose(out, ref, rtol=rtol, atol=atol):
            max_diff = (out - ref).abs().max().item()
            raise AssertionError(f"Failed correctness on {shape}: max_diff={max_diff:.5f}")

        # Cold-L2 timing
        for _ in range(5):
            _ = kernel_fn(*inputs)
        torch.cuda.synchronize(device)

        times = []
        stream = torch.cuda.current_stream(device)
        for _ in range(30):
            flush_buf.zero_()
            s = torch.cuda.Event(enable_timing=True)
            e = torch.cuda.Event(enable_timing=True)
            s.record(stream)
            _ = kernel_fn(*inputs)
            e.record(stream)
            torch.cuda.synchronize(device)
            times.append(s.elapsed_time(e))

        times.sort()
        results[str(shape)] = times[len(times) // 2]

    return results
```

> [!IMPORTANT]
> Submissions that rely on `torch.cuda.synchronize()` inside the timed operator, hardcode specific test shapes, or omit L2 cache flushing in baseline comparisons fail the capstone gate automatically.
