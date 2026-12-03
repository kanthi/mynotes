---
title: Verification, Profiling, and Benchmarking Harness
---

# Verification, Profiling, and Benchmarking Harness

A GPU kernel is production-ready only when three independent harnesses pass: a numerical oracle that bounds floating-point drift across adversarial shapes, a sanitizer and compiler suite that proves memory safety and graph compatibility, and an anti-cheat benchmarking harness that isolates true hardware throughput from L2 cache residency or clock boost artifacts.

## Numerical oracle and floating-point tolerance bounds

Lower-precision formats (BF16, FP16, FP8, NVFP4) trade mantissa bits for tensor core throughput, so bit-exact equality against PyTorch eager execution is neither expected nor desirable. Instead, correctness is defined against an **FP64 reference oracle** using analytical error bounds derived from the unit roundoff $u = 2^{-p}$ of the input and accumulation dtypes:

| Format | Significand Bits ($p$) | Unit Roundoff ($u = 2^{-p}$) | Machine Epsilon ($\epsilon = 2u$) |
| :--- | :--- | :--- | :--- |
| **FP64** | 53 | $1.11 \times 10^{-16}$ | $2.22 \times 10^{-16}$ |
| **FP32** | 24 | $5.96 \times 10^{-8}$ | $1.19 \times 10^{-7}$ |
| **FP16** | 11 | $4.88 \times 10^{-4}$ | $9.77 \times 10^{-4}$ |
| **BF16** | 8 | $3.91 \times 10^{-3}$ | $7.81 \times 10^{-3}$ |
| **FP8 (E4M3)** | 4 | $6.25 \times 10^{-2}$ | $1.25 \times 10^{-1}$ |

For an inner product $y = \sum_{k=1}^K a_k b_k$ computed in FP32 accumulation over BF16 operands, rounding each input introduces relative error $\delta_k$ with $|\delta_k| \le u_{\text{BF16}}$, while accumulation adds $\gamma_K = \frac{K u_{\text{FP32}}}{1 - K u_{\text{FP32}}}$:

$$|\hat{y} - y_{\text{FP64}}| \le \left(2 u_{\text{BF16}} + \gamma_K\right) \sum_{k=1}^K |a_k| |b_k|$$

For uncorrelated zero-mean inputs (such as normalized activations and weights), rounding errors behave as a random walk, scaling with $\sqrt{K}$ rather than $K$. A practical tolerance check sets `rtol` from $u_{\text{out}}$ and `atol` from the expected $\sqrt{K}$ accumulation noise, while separately asserting zero `NaN`/`Inf` values and verifying maximum absolute error on bounded outputs like softmax probabilities.

> [!IMPORTANT]
> Never validate a BF16 kernel against a BF16 PyTorch baseline using default `torch.allclose` (`rtol=1e-5, atol=1e-8`). Default tolerances fail spuriously on valid BF16 rounding, while loose ad-hoc tolerances (`atol=1e-1`) mask silent bugs such as missing causal masks, off-by-one tile boundaries, or uninitialized shared-memory padding.

### Multi-shape and edge-case test suite

Place the verification suite in `tests/test_correctness.py`. Include prime and non-aligned dimensions (`1, 31, 32, 33, 4097`) to force partial warps, tail tiles, and unaligned vector loads, alongside non-contiguous tensor views (transposed or sliced inputs with non-zero storage offsets).

```python
# tests/test_correctness.py
import pytest
import torch


def fp64_reference_gemm(a: torch.Tensor, b: torch.Tensor) -> torch.Tensor:
    """Ground-truth FP64 matrix multiplication cast back to output dtype."""
    return (a.to(torch.float64) @ b.to(torch.float64)).to(a.dtype)


@pytest.mark.parametrize("m", [1, 7, 16, 33, 128])
@pytest.mark.parametrize("n", [31, 64, 4096, 4097])
@pytest.mark.parametrize("k", [32, 128, 4096, 4128])
@pytest.mark.parametrize("non_contiguous", [False, True])
def test_kernel_parity(m: int, n: int, k: int, non_contiguous: bool) -> None:
    torch.manual_seed(42)
    device = torch.device("cuda")

    a = torch.randn((m, k), device=device, dtype=torch.bfloat16) / (k**0.5)
    b = torch.randn((k, n), device=device, dtype=torch.bfloat16)
    if non_contiguous:
        # Exercise non-unit strides and non-zero storage_offset()
        a_pad = torch.randn((m + 2, k + 16), device=device, dtype=torch.bfloat16)
        a_pad[1 : m + 1, :k].copy_(a)
        a = a_pad[1 : m + 1, :k]

    ref = fp64_reference_gemm(a, b)
    # Replace with your registered custom op, e.g. torch.ops.capstone.fused_gemm(a, b)
    out = a @ b

    assert not torch.isnan(out).any(), "Kernel produced NaN values"
    assert not torch.isinf(out).any(), "Kernel produced Inf values"

    # BF16 unit roundoff is ~3.91e-3; allow 4x margin for fused epilogue rounding
    torch.testing.assert_close(out, ref, rtol=1.6e-2, atol=1e-2)
```

## Memory safety and race detection with `compute-sanitizer`

Unit tests often pass despite out-of-bounds reads or shared-memory data races because neighboring allocations absorb small over-reads and warp scheduling hides unsynchronized hazards on a specific GPU. NVIDIA `compute-sanitizer` instruments SASS instructions at runtime across four orthogonal modes:

| Tool | Bug Class Caught | Common Capstone Failure Mode |
| :--- | :--- | :--- |
| `memcheck` | Out-of-bounds global/shared/local access, misaligned 128-bit loads | `float4` / `uint4` load reading past the end of a $K = 4097$ row |
| `racecheck` | Shared-memory RAW, WAR, and WAW hazards | Missing `__syncthreads()` or `cp.async.wait_group` before reading SMEM tile |
| `initcheck` | Reads from uninitialized device or shared memory | Partial boundary tile loaded without predicate zero-fill (`cp.async` size $0$) |
| `synccheck` | Divergent barrier execution (`__syncthreads()` inside conditional) | Early `return` for out-of-bounds threads before block-wide barrier |

Run all four checks in CI with `--error-exitcode 1` so any single violation fails the build:

```bash
#!/usr/bin/env bash
set -euo pipefail

TEST_CMD="pytest -q tests/test_correctness.py -k '33 and 4097'"

for tool in memcheck racecheck initcheck synccheck; do
    echo "=== Running compute-sanitizer --tool ${tool} ==="
    compute-sanitizer \
        --tool "${tool}" \
        --error-exitcode 1 \
        --target-processes all \
        ${TEST_CMD}
done
```

> [!WARNING]
> `compute-sanitizer` slows kernel execution by $10\times$–$50\times$. Run it on a compact, adversarial shape slice (such as `M=33, N=4097, K=4128`) rather than full multi-gigabyte sweeps so CI completes in under two minutes.

## Custom-op, `torch.compile`, and CUDA Graph verification

A kernel that cannot survive `torch.compile(fullgraph=True)` or CUDA Graph capture stalls production serving stacks such as vLLM and SGLang. As detailed in [PyTorch Custom Ops for Kernels](../04-modern-frontier/03b-pytorch-custom-ops-for-kernels.md) and [CUDA Graphs Capture & Replay](../03-attention-and-profiling/01c-cuda-graphs-capture-replay.md), registration via `torch.library` requires a matching `register_fake` meta-kernel and zero host-device synchronization inside the forward path.

Validate schema invariants, graph breaks, and static-address replay in `tests/test_compile.py`:

```python
# tests/test_compile.py
import torch


def test_opcheck_and_compile(custom_op, sample_inputs: tuple[torch.Tensor, ...]) -> None:
    # 1. Verify FakeTensor meta-kernel, schema mutability, and autograd contract
    torch.library.opcheck(custom_op, sample_inputs)

    # 2. Enforce zero graph breaks under TorchDynamo
    explanation = torch._dynamo.explain(custom_op)(*sample_inputs)
    assert explanation.graph_break_count == 0, (
        f"Expected 0 graph breaks, got {explanation.graph_break_count}: "
        f"{explanation.break_reasons}"
    )

    compiled_fn = torch.compile(custom_op, fullgraph=True)
    ref = custom_op(*sample_inputs)
    out = compiled_fn(*sample_inputs)
    torch.testing.assert_close(out, ref, rtol=1e-3, atol=1e-3)


def test_cuda_graph_capture(custom_op, sample_inputs: tuple[torch.Tensor, ...]) -> None:
    # Warmup on a side stream before capture
    s = torch.cuda.Stream()
    s.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(s):
        for _ in range(3):
            _ = custom_op(*sample_inputs)
    torch.cuda.current_stream().wait_stream(s)

    graph = torch.cuda.CUDAGraph()
    with torch.cuda.graph(graph):
        static_out = custom_op(*sample_inputs)

    expected = static_out.clone()
    static_out.zero_()
    graph.replay()
    torch.cuda.synchronize()
    torch.testing.assert_close(static_out, expected, rtol=0.0, atol=0.0)
```

## Anti-cheat benchmarking protocol and Roofline analysis

Naive timing loops (`time.perf_counter()` around a small tensor repeated $1000\times$) measure L2 cache bandwidth and CPU launch overhead rather than HBM throughput, a pitfall examined in [Reward Hacking & False Speedups](../05-ai-written-kernels/04-reward-hacking-false-speedups.md). A defensible benchmark enforces four controls:

1. **L2 Cache Flushing**: Modern datacenter GPUs carry large L2 caches ($50\text{ MiB}$ on H100 SXM5, $126\text{ MiB}$ on B200). Before every timed iteration, overwrite a scratch buffer of size $B_{\text{flush}} \ge 2 \times \text{L2\_size}$ (e.g., $256\text{ MiB}$) to evict input weights and KV caches back to HBM.
2. **Clock Locking and Thermal Warmup**: Lock SM and memory clocks (`sudo nvidia-smi -lgc <freq>` when permitted) and run $\ge 25$ warmup iterations so boost clocks stabilize before recording.
3. **Device-Side Event Timing**: Use `torch.cuda.Event(enable_timing=True)` pairs rather than wall-clock timers, and report the **median** and **interquartile range (IQR)** across $\ge 100$ iterations.
4. **Roofline Ceiling Normalization**: Compare achieved throughput against the theoretical hardware ceiling for the kernel's arithmetic intensity $I = \frac{\text{FLOPs}}{\text{Bytes}_{\text{HBM}}}$:

$$P_{\text{attained}} \le \min\left(P_{\text{peak}}, \; I \cdot \beta_{\text{HBM}}\right)$$

On an **H100 SXM5** ($P_{\text{peak, BF16}} = 989\text{ TFLOP/s}$, $\beta_{\text{HBM3}} = 3.35\text{ TB/s}$), the Roofline ridge point is:

$$I^* = \frac{989 \times 10^{12}\text{ FLOP/s}}{3.35 \times 10^{12}\text{ B/s}} \approx 295.2\text{ FLOP/byte}$$

For a **Track 2** decode GEMM ($M = 8, N = 4096, K = 14336$) in W4A16 (4-bit weights, 16-bit activations/outputs), total FLOPs are $2 M N K = 9.395 \times 10^8\text{ FLOP}$, while HBM traffic (reading $A$ in BF16, $W$ in INT4, and writing $C$ in BF16) is:

$$\text{Bytes}_{\text{HBM}} = 2MK + 0.5NK + 2MN \approx 2.30 \times 10^5 + 2.94 \times 10^7 + 6.55 \times 10^4 \approx 29.66\text{ MB}$$

The resulting arithmetic intensity is $I = \frac{9.395 \times 10^8}{2.966 \times 10^7} \approx 31.7\text{ FLOP/byte} \ll I^*$, proving the kernel is strictly memory-bandwidth-bound with a theoretical ceiling of $31.7 \times 3.35\text{ TB/s} \approx 106.1\text{ TFLOP/s}$ (or $3.35\text{ TB/s}$ effective HBM bandwidth). Comparing against $989\text{ TFLOP/s}$ would misrepresent a $90\%$-efficient memory-bound kernel as $9.6\%$ utilized.

```python
# benchmarks/bench_roofline.py
import statistics
import torch


def benchmark_with_l2_flush(
    fn,
    inputs: tuple[torch.Tensor, ...],
    flops: int,
    hbm_bytes: int,
    warmup: int = 25,
    iters: int = 100,
    flush_mb: int = 256,
) -> dict[str, float]:
    flush_buf = torch.empty((flush_mb * 1024 * 1024 // 4,), device="cuda", dtype=torch.float32)

    for _ in range(warmup):
        flush_buf.zero_()
        fn(*inputs)
    torch.cuda.synchronize()

    times_ms: list[float] = []
    for _ in range(iters):
        flush_buf.zero_()
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        fn(*inputs)
        end.record()
        end.synchronize()
        times_ms.append(start.elapsed_time(end))

    times_ms.sort()
    median_ms = statistics.median(times_ms)
    q1 = times_ms[len(times_ms) // 4]
    q3 = times_ms[(3 * len(times_ms)) // 4]
    sec = median_ms * 1e-3

    return {
        "median_ms": median_ms,
        "iqr_ms": q3 - q1,
        "tflops": (flops / sec) / 1e12,
        "hbm_gbps": (hbm_bytes / sec) / 1e9,
        "arithmetic_intensity": flops / hbm_bytes,
    }
```

## Automated Nsight Compute (`ncu`) profiling harness

Benchmark timers tell you *how fast* a kernel ran; Nsight Compute (`ncu`) tells you *which hardware unit* limited throughput. Use `benchmarks/ncu_profile.sh` (building on [Nsight Compute Basics](../03-attention-and-profiling/01d-nsight-compute-basics.md)) to isolate a single kernel launch and export both a `.ncu-rep` file for GUI inspection and a CSV summary for automated diffing:

```bash
#!/usr/bin/env bash
# benchmarks/ncu_profile.sh
set -euo pipefail

KERNEL_REGEX="${1:-fused_kernel}"
OUT_DIR="benchmarks/ncu_reports"
mkdir -p "${OUT_DIR}"

ncu \
    --kernel-name "regex:${KERNEL_REGEX}" \
    --launch-skip 5 \
    --launch-count 1 \
    --set full \
    --export "${OUT_DIR}/latest" \
    --force-overwrite \
    python benchmarks/bench_roofline.py --single-shot

ncu --import "${OUT_DIR}/latest.ncu-rep" --page raw --csv \
    > "${OUT_DIR}/latest_raw.csv"
```

Map the top warp stall reason in `WarpStateStats` directly to its architectural fix:

| Dominant Stall Reason | Hardware Bottleneck | Targeted Kernel Optimization |
| :--- | :--- | :--- |
| `Stall Long Scoreboard` | Unhidden HBM/L2 global memory latency | Add multi-stage `cp.async` / TMA double-buffering; increase Split-K or tile ILP |
| `Stall MIO Throttle` | Shared-memory bank conflicts or SFU saturation | Swizzle SMEM indices (`XOR` row/col bits); replace `expf`/`rcpf` with `__expf` or LUTs |
| `Stall Wait` | Register dependency chains or Tensor Core pipe stall | Unroll K-loop; interleave `mma.sync` / `wgmma` with independent address math |
| `Stall Barrier` | Warp imbalance inside a CTA (`__syncthreads()`) | Balance producer/consumer warp counts; replace block barriers with `mbarrier` |
| `Stall Short Scoreboard` | Shared-memory or register-file latency | Widen `ldmatrix` / `lds.128` vector widths; reduce register pressure via `__launch_bounds__` |

## Summary

- Lock down an **FP64 numerical oracle** with analytical unit-roundoff tolerances (`rtol`, `atol`) and prime/non-contiguous shape coverage before optimizing.
- Gate every kernel change on all four **`compute-sanitizer`** tools (`memcheck`, `racecheck`, `initcheck`, `synccheck`) plus `torch.library.opcheck`, `torch.compile(fullgraph=True)`, and CUDA Graph capture tests.
- Benchmark with a **$\ge 256\text{ MiB}$ L2 flush buffer**, device-side `cuda.Event` timers, and median/IQR statistics normalized against the exact hardware Roofline ceiling.
- Drive every optimization step from **`ncu` warp stall counters** rather than guesswork.
