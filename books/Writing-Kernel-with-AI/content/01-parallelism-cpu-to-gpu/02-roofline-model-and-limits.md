---
title: 'Roofline Lab: Predict Then Measure'
---
# Roofline Lab: Predict Then Measure

Writing a fast kernel without knowing the hardware ceiling is guesswork. Before inspecting profiler traces or rewriting loops, calculate the theoretical upper bound from first principles, predict which resource saturates first, and then verify that prediction against measured hardware counters.

## Deriving the Roofline Model

Every kernel performs some total number of arithmetic operations $W$ (measured in FLOPs) while moving $Q$ bytes of data between compute units and a target level of the memory hierarchy (typically main memory: DDR5 on CPU, HBM3/HBM3e on GPU).

The ratio of work to data movement is the **Arithmetic Intensity** (also called operational intensity), $I$:

$$I = \frac{W}{Q} \quad \left[\frac{\text{FLOP}}{\text{byte}}\right]$$

Let $P_{\text{peak}}$ be the hardware's peak sustained compute throughput ($\text{FLOP/s}$) for the target precision, and $B_{\text{peak}}$ be the peak sustained memory bandwidth ($\text{byte/s}$).

- Execution time cannot be shorter than the time required to compute $W$ FLOPs: $t_{\text{compute}} \ge W / P_{\text{peak}}$.
- Execution time cannot be shorter than the time required to transfer $Q$ bytes: $t_{\text{mem}} \ge Q / B_{\text{peak}}$.

Assuming compute and memory transfers overlap completely (the optimistic limit), total time is bounded below by the slower of the two:

$$t \ge \max\left(\frac{W}{P_{\text{peak}}}, \, \frac{Q}{B_{\text{peak}}}\right)$$

Dividing $W$ by $t$ yields the **Roofline equation** for attainable performance $P(I)$:

$$P(I) \le \min\left(P_{\text{peak}}, \, I \cdot B_{\text{peak}}\right)$$

### The Ridge Point

The transition between the memory-bound slope ($I \cdot B_{\text{peak}}$) and the compute-bound ceiling ($P_{\text{peak}}$) occurs at the **ridge point** $I^*$:

$$I^* = \frac{P_{\text{peak}}}{B_{\text{peak}}} \quad \left[\frac{\text{FLOP}}{\text{byte}}\right]$$

- If $I < I^*$, the kernel is **memory-bandwidth-bound**. Doubling ALU count or clock speed yields zero speedup; only reducing $Q$ (fusion, quantization, tiling) or increasing $B_{\text{peak}}$ helps.
- If $I > I^*$, the kernel is **compute-bound**. Memory bandwidth is underutilized; optimization must target vectorization, Tensor Core utilization, instruction mix, and latency hiding.

## Hardware Ridge Points (2025–2026)

Hardware compute throughput has scaled much faster than DRAM bandwidth, pushing ridge points sharply upward—especially for low-precision Tensor Cores.

| Architecture | Precision / Unit | Peak Compute ($P_{\text{peak}}$) | Peak Memory BW ($B_{\text{peak}}$) | Ridge Point ($I^*$) |
| :--- | :--- | :--- | :--- | :--- |
| Server CPU (64-core) | FP32 AVX-512 | $\sim 5\text{ TFLOP/s}$ | $0.40\text{ TB/s}$ (DDR5) | $12.5\text{ FLOP/byte}$ |
| NVIDIA H100 SXM5 | FP32 CUDA Cores | $67\text{ TFLOP/s}$ | $3.35\text{ TB/s}$ (HBM3) | $20.0\text{ FLOP/byte}$ |
| NVIDIA H100 SXM5 | BF16/FP16 Tensor Core (dense) | $989\text{ TFLOP/s}$ | $3.35\text{ TB/s}$ (HBM3) | $295.2\text{ FLOP/byte}$ |
| NVIDIA H100 SXM5 | FP8 Tensor Core (dense) | $1{,}979\text{ TFLOP/s}$ | $3.35\text{ TB/s}$ (HBM3) | $590.7\text{ FLOP/byte}$ |
| NVIDIA B200 SXM | BF16/FP16 Tensor Core (dense) | $2{,}250\text{ TFLOP/s}$ | $8.00\text{ TB/s}$ (HBM3e) | $281.3\text{ FLOP/byte}$ |
| NVIDIA B200 SXM | NVFP4 Tensor Core (dense) | $9{,}000\text{ TFLOP/s}$ | $8.00\text{ TB/s}$ (HBM3e) | $1{,}125.0\text{ FLOP/byte}$ |

> [!IMPORTANT]
> On an H100 using BF16 Tensor Cores, a kernel must perform **295 FLOPs for every byte** read from or written to HBM3 just to break even between memory and compute. Virtually all elementwise ops, normalizations, and small-batch GEMVs fall deep in the memory-bound regime.

## Worked Predictions: Three Canonical Kernels

### 1. Elementwise Vector Add ($z = x + y$)

For $N$ FP32 elements (4 bytes each), the kernel reads $x$ ($4N$ bytes), reads $y$ ($4N$ bytes), and writes $z$ ($4N$ bytes), performing $N$ additions:

$$W = N, \quad Q = 12N\text{ bytes} \implies I = \frac{1}{12} \approx 0.083\text{ FLOP/byte}$$

On an H100 SXM5 ($B_{\text{peak}} = 3.35\text{ TB/s}$), attainable compute throughput is capped at:

$$P = 0.083 \times 3{,}350\text{ GB/s} \approx 279\text{ GFLOP/s}$$

That is **$0.4\%$** of the H100's $67\text{ TFLOP/s}$ FP32 peak, yet it can still achieve $90\%+$ of HBM3 bandwidth—an optimal kernel!

### 2. Dense Square GEMM ($C = A \cdot B$)

For $A, B, C \in \mathbb{R}^{N \times N}$ in BF16 (2 bytes per element) accumulated in FP32:

$$W = 2N^3, \quad Q_{\min} = 2 \cdot (3N^2) = 6N^2\text{ bytes}$$

$$I_{\text{GEMM}} = \frac{2N^3}{6N^2} = \frac{N}{3}\text{ FLOP/byte}$$

For $N = 4096$, $I_{\text{GEMM}} = 4096 / 3 \approx 1{,}365\text{ FLOP/byte} \gg 295.2\text{ FLOP/byte}$. Even accounting for imperfect L2 reuse where $Q$ is $2\times$ to $3\times$ higher than $Q_{\min}$, the kernel remains firmly compute-bound on Tensor Cores.

### 3. Autoregressive LLM Decode GEMV ($M = 1$)

During single-request autoregressive token generation, the activation is a vector ($M = 1, K = 8192, N = 8192$) multiplied by a BF16 weight matrix $W \in \mathbb{R}^{K \times N}$:

$$W = 2 \cdot 1 \cdot K \cdot N, \quad Q \approx 2(K + KN + N) \approx 2KN\text{ bytes}$$

$$I_{\text{GEMV}} \approx \frac{2KN}{2KN} = 1.0\text{ FLOP/byte}$$

Even though matrix multiplication is "compute-intensive" in training or large-batch prefill, $M=1$ decode has $I \approx 1\text{ FLOP/byte}$ on a $295\text{ FLOP/byte}$ machine—achieving less than $0.4\%$ of Tensor Core peak. This explains why batching requests ($M = B$) or quantizing weights to INT4/FP4 directly multiplies decode throughput.

## Kernel Fusion Through the Roofline Lens

Suppose a Transformer block runs three unfused BF16 kernels sequentially on a tensor of $N$ elements: `add` (residual), `rmsnorm`, and `silu`.

- **Unfused**: Each kernel reads inputs and writes outputs to HBM. Counting minimum traffic:
  - Residual add ($x + r$): $2N$ read + $N$ write $= 3N$ elements ($6N$ bytes).
  - RMSNorm: $N$ read + $N$ write $= 2N$ elements ($4N$ bytes).
  - SiLU: $N$ read + $N$ write $= 2N$ elements ($4N$ bytes).
  - Total HBM traffic: $Q_{\text{unfused}} = 14N$ bytes.
- **Fused**: One kernel reads $x$ and $r$ once ($4N$ bytes), performs all arithmetic in registers/shared memory, and writes the final output once ($2N$ bytes):
  - Total HBM traffic: $Q_{\text{fused}} = 6N$ bytes—a $2.33\times$ reduction in memory traffic and up to $2.33\times$ wall-clock speedup, plus elimination of two kernel launch overheads.

## Lab Protocol: Predict, Benchmark, Verify

Never trust a single uncached timing call. GPU clocks boost dynamically, L2 cache retains recently written tensors across iterations, and kernel launches are asynchronous on the host.

1. **Predict**: Compute $W$, $Q_{\min}$, $I = W / Q_{\min}$, and $t_{\text{pred}} = \max(W / P_{\text{peak}}, Q_{\min} / B_{\text{peak}})$.
2. **Benchmark cleanly**:
   - Warm up the GPU so JIT compilation, allocator pools, and clock frequencies stabilize.
   - Flush the L2 cache between timed iterations (e.g., memset a buffer larger than L2, typically $> 64\text{ MB}$ on H100) when measuring cold HBM bandwidth.
   - Use `torch.cuda.Event(enable_timing=True)` (or `cudaEventElapsedTime`) around multiple iterations and report the median.
3. **Verify with hardware counters**: Measure actual bytes transferred (`dram__bytes.sum`) and actual FLOPs executed via NVIDIA Nsight Compute (`ncu`) rather than assuming $Q = Q_{\min}$.

```python
import torch

def benchmark_kernel(fn, *args, warmup=20, iters=100, flush_l2=True):
    # Pre-allocate an L2 flush buffer larger than typical 50-60 MiB L2 caches.
    l2_buffer = torch.empty(128 * 1024 * 1024 // 4, dtype=torch.float32, device="cuda") if flush_l2 else None

    for _ in range(warmup):
        fn(*args)
    torch.cuda.synchronize()

    starts = [torch.cuda.Event(enable_timing=True) for _ in range(iters)]
    ends = [torch.cuda.Event(enable_timing=True) for _ in range(iters)]

    for i in range(iters):
        if l2_buffer is not None:
            l2_buffer.zero_()
        starts[i].record()
        fn(*args)
        ends[i].record()

    torch.cuda.synchronize()
    times_ms = sorted(s.elapsed_time(e) for s, e in zip(starts, ends))
    return times_ms[len(times_ms) // 2]  # Median in milliseconds

if __name__ == "__main__":
    n = 64 * 1024 * 1024  # 64M elements = 256 MiB per tensor
    x = torch.randn(n, dtype=torch.float32, device="cuda")
    y = torch.randn(n, dtype=torch.float32, device="cuda")
    out = torch.empty_like(x)

    median_ms = benchmark_kernel(lambda: torch.add(x, y, out=out))
    bytes_moved = 3 * x.numel() * x.element_size()
    achieved_gb_s = (bytes_moved / 1e9) / (median_ms / 1e3)
    print(f"Median: {median_ms:.3f} ms | Achieved BW: {achieved_gb_s:.1f} GB/s")
```

## Audit the bandwidth calculation

The example counts two input reads and one output write. For 67,108,864 elements at four bytes each that is 805,306,368 logical bytes, or 768 MiB. A hypothetical median of 0.300 ms gives 2,684.35 GB/s. Dividing by 0.300 without converting milliseconds to seconds understates throughput by a factor of 1,000.

This is **effective bandwidth**. The numerator comes from the algorithm. To estimate traffic at the memory controller, divide measured DRAM bytes by the matching execution time. If a profiler reports 600,000,000 bytes for that same interval, the measured rate is 2,000 GB/s. The two rates answer different questions.

If effective bandwidth exceeds a published device limit, check cache reuse, timing units and which operations the events bracket. Repeat with a larger working set and compare measured bytes per element. Before changing the kernel, verify the output against a reference outside the timed interval.

For the next investigation, see [The CUDA Programming Model & GPU Puzzles](03-cuda-programming-model.md) and [The Memory Hierarchy in Anger: Matrix Transpose](04-memory-hierarchy-and-coalescing.md).
