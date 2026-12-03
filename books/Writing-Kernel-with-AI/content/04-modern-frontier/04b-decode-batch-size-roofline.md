---
title: 'Decode Is Memory-Bound: Measuring the Batch-Size Knee'
---

# Decode Is Memory-Bound: Measuring the Batch-Size Knee

Autoregressive decode generates one token per active sequence per forward pass. Unlike prefill, where $S_{\text{prompt}}$ tokens reuse every weight matrix $S_{\text{prompt}}$ times, decode at batch size $B = 1$ reads gigabytes of model weights from HBM only to perform a single vector-matrix product. Increasing the batch size $B$ amortizes that single weight read across $B$ tokens—until $B$ reaches a hardware-determined **batch-size knee** $B^*$ where the GPU transitions from HBM-bandwidth-bound to Tensor-Core-compute-bound.

![Batching amortizes one weight read over B tokens, shifting linear projections up the roofline slope until they hit the Tensor Core compute ceiling at the batch-size knee.](../../images/diagram-decode-batch-roofline.svg)

## Arithmetic Intensity of a Batched Linear Layer

Consider a single linear projection $Y = XW$ with input $X \in \mathbb{R}^{B \times d_{\text{in}}}$ and weight $W \in \mathbb{R}^{d_{\text{in}} \times d_{\text{out}}}$. Let $p_w$ be the weight storage size in bytes per element ($p_w = 2$ for BF16/FP16, $p_w = 1$ for FP8/INT8, $p_w = 0.5$ for FP4/INT4) and $p_a$ be the activation size in bytes per element.

Assuming $W$ fits in neither L2 cache nor SRAM across layers (which holds for modern 7B–405B models), each forward step performs:

$$
\text{FLOPs}(B) = 2 \, B \, d_{\text{in}} \, d_{\text{out}}
$$

$$
\text{Bytes}(B) = p_w \, d_{\text{in}} \, d_{\text{out}} + p_a \, B \, (d_{\text{in}} + d_{\text{out}})
$$

The arithmetic intensity $I(B)$ in FLOPs per byte is therefore:

$$
I(B) = \frac{2 \, B \, d_{\text{in}} \, d_{\text{out}}}{p_w \, d_{\text{in}} \, d_{\text{out}} + p_a \, B \, (d_{\text{in}} + d_{\text{out}})}
$$

In typical Transformer projections where $d_{\text{in}}, d_{\text{out}} \ge 4096$ and $B \ll d_{\text{in}}$, the activation traffic term $p_a B (d_{\text{in}} + d_{\text{out}})$ is two orders of magnitude smaller than the weight traffic $p_w d_{\text{in}} d_{\text{out}}$. Dropping the small activation term yields the foundational decode scaling law:

$$
I(B) \approx \frac{2 B}{p_w}
$$

Every doubling of the batch size $B$ doubles the arithmetic intensity—and every halving of weight precision $p_w$ (e.g., BF16 $\to$ FP8 $\to$ NVFP4) also doubles $I(B)$ for the same $B$.

## Computing the Ridge Point on H100 and B200

On the roofline model (see [Roofline Model and Hardware Limits](../01-parallelism-cpu-to-gpu/02-roofline-model-and-limits.md)), a kernel transitions from memory-bound to compute-bound at the hardware **ridge point**:

$$
I_{\text{ridge}} = \frac{\Pi_{\text{peak}}}{\beta_{\text{HBM}}}
$$

where $\Pi_{\text{peak}}$ is peak Tensor Core FLOP/s for the target math precision and $\beta_{\text{HBM}}$ is sustainable HBM bandwidth in bytes/s. Setting $I(B^*) = I_{\text{ridge}}$ gives the theoretical batch-size knee $B^*$:

$$
B^* \approx \frac{p_w \cdot I_{\text{ridge}}}{2} = \frac{p_w \cdot \Pi_{\text{peak}}}{2 \, \beta_{\text{HBM}}}
$$

Using dense (non-sparse) Tensor Core peak specs:

| GPU | Weight / Math Format | Peak Dense Tensor FLOP/s ($\Pi_{\text{peak}}$) | HBM Bandwidth ($\beta_{\text{HBM}}$) | Ridge Point $I_{\text{ridge}}$ (FLOP/B) | Theoretical Knee $B^*$ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **H100 SXM5** | BF16 ($p_w = 2$) | $989\text{ TFLOP/s}$ | $3.35\text{ TB/s}$ | $295.2$ | $\mathbf{295}$ |
| **H100 SXM5** | FP8 ($p_w = 1$) | $1{,}979\text{ TFLOP/s}$ | $3.35\text{ TB/s}$ | $590.7$ | $\mathbf{295}$ |
| **B200 SXM** | BF16 ($p_w = 2$) | $2{,}250\text{ TFLOP/s}$ | $8.0\text{ TB/s}$ | $281.3$ | $\mathbf{281}$ |
| **B200 SXM** | FP8 ($p_w = 1$) | $4{,}500\text{ TFLOP/s}$ | $8.0\text{ TB/s}$ | $562.5$ | $\mathbf{281}$ |
| **B200 SXM** | NVFP4 ($p_w \approx 0.5625$) | $9{,}000\text{ TFLOP/s}$ | $8.0\text{ TB/s}$ | $1{,}125.0$ | $\mathbf{316}$ |

> [!NOTE]
> Notice the striking invariance across precisions when both weights *and* compute scale together: moving from BF16 to FP8 halves $p_w$ (halving weight bytes) while doubling $\Pi_{\text{peak}}$, leaving the knee $B^*$ near $\approx 280\text{–}300$ tokens! By contrast, **weight-only quantization** (e.g., W4A16: $p_w = 0.5$ bytes with BF16 Tensor Cores) halves $p_w$ without doubling $\Pi_{\text{peak}}$, cutting the knee in half to $B^* \approx 74$ on H100.

For NVFP4 on Blackwell, each 16-element E2M1 block carries an 8-bit E4M3 scale factor, so the effective bytes per weight is $p_w = 0.5 + \frac{1}{16} = 0.5625$ bytes, giving $B^* = \frac{0.5625 \times 1125}{2} \approx 316$.

In practice, sustainable HBM3/HBM3e bandwidth is roughly $80\text{–}85\%$ of theoretical peak and small-$M$ GEMM Tensor Core efficiency is $70\text{–}85\%$ due to tile quantization (e.g., a $128 \times 256$ MMA tile wastes compute when $B$ is not a multiple of $64$ or $128$). Consequently, the empirical knee typically appears around $B \in [128, 256]$.

## Including KV-Cache Bandwidth in the Knee

Linear layers are only half of a Transformer block. In self-attention decode, each request $i \in \{1, \dots, B\}$ has its own private KV cache of context length $S_i$. Even with Grouped-Query Attention (GQA) having $n_{\text{kv}}$ KV heads and head dimension $d_h$, reading the KV cache for all $B$ requests moves:

$$
\text{Bytes}_{\text{KV}}(B) = 2 \, B \, \bar{S} \, n_{\text{kv}} \, d_h \, p_{\text{kv}}
$$

while performing $4 \, B \, \bar{S} \, n_q \, d_h$ FLOPs ($QK^\top$ and $PV$). The arithmetic intensity of decode attention is therefore independent of $B$:

$$
I_{\text{attn}} \approx \frac{4 \, B \, \bar{S} \, n_q \, d_h}{2 \, B \, \bar{S} \, n_{\text{kv}} \, d_h \, p_{\text{kv}}} = \frac{2 \, g}{p_{\text{kv}}}
$$

where $g = n_q / n_{\text{kv}}$ is the GQA group size. For Llama-3-70B ($g = 8$) in BF16 KV cache ($p_{\text{kv}} = 2$), $I_{\text{attn}} \approx 8\text{ FLOP/byte}$ regardless of whether $B = 1$ or $B = 512$.

> [!WARNING]
> Because attention decode has constant arithmetic intensity $2g / p_{\text{kv}} \ll I_{\text{ridge}}$, batching alone *never* makes attention compute-bound. At long context lengths ($\bar{S} \ge 8192$) and large $B$, KV-cache reads surpass linear weight reads as the dominant HBM bottleneck, making KV-cache quantization and Multi-Head Latent Attention (MLA) essential.

## Microbenchmarking the Knee in PyTorch and Triton

To measure the actual knee on your GPU, sweep $B$ across powers of two for a realistic projection shape (e.g., Llama-3-70B MLP up-projection $d_{\text{in}} = 8192, d_{\text{out}} = 28672$) using CUDA events and L2 cache flushing so weight reads reflect cold HBM traffic rather than L2 hits:

```python
import torch

def benchmark_decode_knee(
    d_in: int = 8192,
    d_out: int = 28672,
    batches: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024),
    iters: int = 100,
):
    device = "cuda"
    dtype = torch.bfloat16
    w = torch.randn(d_in, d_out, device=device, dtype=dtype)
    # 256 MB buffer to flush L2 cache between timed iterations
    l2_flush = torch.empty(64 * 1024 * 1024, device=device, dtype=torch.int32)

    print(f"{'B':>6} | {'Time (us)':>10} | {'TFLOP/s':>9} | {'BW (GB/s)':>10} | {'AI (F/B)':>8}")
    print("-" * 55)

    for b in batches:
        x = torch.randn(b, d_in, device=device, dtype=dtype)
        # Warmup
        for _ in range(10):
            _ = x @ w
        torch.cuda.synchronize()

        times_ms = []
        for _ in range(iters):
            l2_flush.zero_()
            start = torch.cuda.Event(enable_timing=True)
            end = torch.cuda.Event(enable_timing=True)
            start.record()
            _ = x @ w
            end.record()
            torch.cuda.synchronize()
            times_ms.append(start.elapsed_time(end))

        median_s = sorted(times_ms)[iters // 2] * 1e-3
        flops = 2.0 * b * d_in * d_out
        bytes_moved = 2.0 * (d_in * d_out + b * (d_in + d_out))
        tflops = (flops / median_s) / 1e12
        bw_gbs = (bytes_moved / median_s) / 1e9
        ai = flops / bytes_moved
        print(f"{b:>6} | {median_s*1e6:>10.1f} | {tflops:>9.2f} | {bw_gbs:>10.1f} | {ai:>8.2f}")

if __name__ == "__main__":
    benchmark_decode_knee()
```

Running this sweep on an H100 SXM5 typically produces three distinct regions:
1. **$B = 1\text{–}16$**: Time stays nearly flat ($\approx 150\text{–}170\,\mu\text{s}$), achieved bandwidth climbs toward $\sim 2.8\text{ TB/s}$, and TFLOP/s scales linearly with $B$.
2. **$B = 32\text{–}128$**: Tensor Core tile utilization improves as $B$ fills cuBLAS `128x128` or `64x256` MMA tiles; latency rises modestly while TFLOP/s continues climbing.
3. **$B \ge 256$**: Achieved bandwidth drops sharply as the kernel hits the Tensor Core compute ceiling ($\sim 750\text{–}850\text{ TFLOP/s}$ sustained), and latency begins scaling linearly with $B$.

## Scheduling Implications: Chunked Prefill and Disaggregation

The batch-size knee directly dictates how serving schedulers pack requests:

- **Chunked Prefill**: A pure decode batch of $B = 32$ requests sits far to the left of $B^*$ on the roofline, wasting $\sim 85\%$ of Tensor Core capacity. By appending a chunk of $C = 256$ prefill tokens to the same forward pass, the linear projections see $B_{\text{eff}} = 32 + 256 = 288 \approx B^*$. The linear layers execute in roughly the same wall-clock time as $B = 32$ alone, yielding "free" prefill compute up to the knee.
- **Latency vs. Throughput Trade-off**: Beyond $B^*$, every extra token in the batch increases step latency linearly, degrading **Time-Per-Output-Token (TPOT)**. Production SLOs (e.g., $\text{TPOT} \le 30\text{ ms}$) therefore cap the maximum decode batch size right around or slightly below $B^*$, while **prefill-decode disaggregation** routes long prompts to dedicated prefill replicas that operate purely in the compute-bound regime ($C \gg B^*$).
