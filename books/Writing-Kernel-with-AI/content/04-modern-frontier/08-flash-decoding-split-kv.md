---
title: 'Flash-Decoding: Split-KV Attention for Long-Context Decode'
---

# Flash-Decoding: Split-KV Attention for Long-Context Decode

Standard FlashAttention parallelizes over the batch size $B$, query head count $H_q$, and query sequence tiles $\lceil M / B_r \rceil$. During prefill ($M \gg 1$), this produces thousands of thread blocks that saturate every Streaming Multiprocessor (SM) on the GPU. During autoregressive decode, however, $M = 1$. The grid collapses to $B \times H_q$ thread blocks.

On an NVIDIA H100 SXM GPU with $132$ SMs and $3.35\text{ TB/s}$ of HBM3 bandwidth, serving a single long-context request ($B = 1$, $H_q = 32$, $H_{kv} = 8$, $d_h = 128$, $N = 65{,}536$) launches only $32$ thread blocks—leaving $100$ of the $132$ SMs completely idle ($24.2\%$ SM utilization). Worse, decode attention is strictly memory-bandwidth bound: each query token loads $2 \cdot N \cdot d_h$ elements of $K$ and $V$ for just $4 \cdot N \cdot d_h$ FLOPs, yielding an arithmetic intensity of:

$$\text{AI}_{\text{decode}} = \frac{4 N d_h}{2 \cdot 2 N d_h} = 1.0\text{ FLOP/byte (BF16)}$$

With only $32$ active blocks issuing memory requests, the GPU cannot generate enough concurrent warps in flight to hide HBM3 latency or saturate the memory controllers. **Flash-Decoding** (Split-KV) restores full GPU occupancy by adding a third parallelization axis: splitting the KV sequence $N$ across $S$ independent thread blocks per head.

## Two-Stage Split-KV Algorithm

Flash-Decoding decomposes decode attention into two lightweight kernels:

### Stage 1: Parallel Split-KV Attention

Partition the key-value sequence $[0, N)$ into $S$ contiguous chunks of size $C = \lceil N / S \rceil$, where split $s \in \{0, \dots, S-1\}$ covers keys $[s C,\, \min(N, (s+1)C))$. Launch a 3D grid of $B \times H_q \times S$ (or $B \times H_{kv} \times S$ when packing GQA query groups) thread blocks.

Each block $(b, h_q, s)$ runs standard online softmax over its assigned chunk of length $\le C$, producing two outputs in a small temporary workspace:
1. The unnormalized or locally normalized partial output vector $\tilde{O}_s \in \mathbb{R}^{d_h}$ in FP32.
2. The scalar log-sum-exp of its chunk's attention logits:

$$\text{LSE}_s = m_s + \log\left(\sum_{j \in \text{chunk } s} \exp(s_j - m_s)\right), \qquad m_s = \max_{j \in \text{chunk } s} s_j$$

If a split has no valid tokens (for example, variable-length sequences in a batch where $s C \ge N_b$), the block writes $\text{LSE}_s = -\infty$ and $\tilde{O}_s = \mathbf{0}$.

### Stage 2: Log-Sum-Exp Reduction

A second kernel launches $B \times H_q$ thread blocks, each reading the $S$ pairs $\{(\tilde{O}_s, \text{LSE}_s)\}_{s=0}^{S-1}$ and combining them exactly via numerically stable log-sum-exp rescaling:

$$m_{\text{global}} = \max_{0 \le s < S} \text{LSE}_s$$

$$w_s = \exp(\text{LSE}_s - m_{\text{global}}), \qquad W = \sum_{s=0}^{S-1} w_s$$

$$O = \frac{1}{W} \sum_{s=0}^{S-1} w_s \tilde{O}_s$$

Because softmax normalization is associative when tracking both the partial vector $\tilde{O}_s$ and its log-sum-exp $\text{LSE}_s$, Stage 2 recovers the exact mathematical output of full-sequence attention up to floating-point rounding.

> [!NOTE]
> **GQA Query Packing**: When $H_q / H_{kv} = G > 1$ (e.g., $G = 4$ or $G = 8$), launching $B \times H_{kv} \times S$ blocks where each block loads $G$ query vectors $[G, d_h]$ against a single shared $(K_s, V_s)$ load cuts HBM reads of the KV cache by a factor of $G$. For $G \ge 8$, the $G \times d_h$ inner loop can also leverage Tensor Cores (`tl.dot`) instead of vector-matrix `tl.sum`.

## Concrete Occupancy and Workspace Numbers

Returning to our H100 example ($B = 1, H_q = 32, H_{kv} = 8, d_h = 128, N = 65{,}536$, BF16 KV cache):

- **Total KV cache read per step**: $2 \times 8 \times 65{,}536 \times 128 \times 2\text{ bytes} = 256\text{ MiB}$.
- **Without Split-KV** ($S = 1$): $32$ blocks $\implies 0.24$ blocks/SM. Measured bandwidth typically stalls around $0.6\text{–}0.9\text{ TB/s}$.
- **With Split-KV** ($S = 16$, $C = 4096$): $32 \times 16 = 512$ blocks $\implies 3.88$ blocks/SM, saturating all $132$ SMs and approaching $> 2.8\text{ TB/s}$ effective HBM3 throughput ($\sim 91\text{ }\mu\text{s}$ latency).
- **Workspace memory**:
  $$M_{\text{ws}} = B \cdot H_q \cdot S \cdot (d_h \cdot 4 + 4)\text{ bytes} = 1 \times 32 \times 16 \times (512 + 4) = 264{,}192\text{ bytes} \approx 258\text{ KiB}$$
  The entire workspace fits inside H100 L2 cache ($50\text{ MiB}$), so Stage 2 never touches HBM3.

> [!TIP]
> Choose $S$ dynamically based on $B \cdot H_q$ and the GPU's SM count $N_{\text{SM}}$. A standard heuristic targets $\ge 4 \cdot N_{\text{SM}}$ total blocks while keeping chunk size $C \ge 256$ (and aligned to the KV page size $P$ in paged caches) so Stage 2 reduction overhead stays below $5\%$ of Stage 1 time.

## Triton Implementation: Stage 1 and Stage 2

Below is a complete, production-structured two-stage Split-KV implementation in Triton supporting GQA and variable sequence lengths (`SeqLens`):

```python
import triton
import triton.language as tl


@triton.jit
def _flash_decode_stage1(
    Q, K, V, Mid_O, Mid_LSE, SeqLens,
    stride_qb, stride_qh, stride_qd,
    stride_kb, stride_kh, stride_kn, stride_kd,
    stride_vb, stride_vh, stride_vn, stride_vd,
    stride_mob, stride_moh, stride_mos, stride_mod,
    stride_mlb, stride_mlh, stride_mls,
    sm_scale,
    G: tl.constexpr,
    SPLIT_SIZE: tl.constexpr,
    BLOCK_N: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    b = tl.program_id(0)
    h_q = tl.program_id(1)
    s = tl.program_id(2)
    h_kv = h_q // G

    seq_len = tl.load(SeqLens + b)
    kv_start = s * SPLIT_SIZE
    if kv_start >= seq_len:
        tl.store(Mid_LSE + b * stride_mlb + h_q * stride_mlh + s * stride_mls, float("-inf"))
        return

    kv_end = tl.minimum(kv_start + SPLIT_SIZE, seq_len)
    offs_d = tl.arange(0, HEAD_DIM)
    q = tl.load(Q + b * stride_qb + h_q * stride_qh + offs_d * stride_qd)

    k_base = K + b * stride_kb + h_kv * stride_kh
    v_base = V + b * stride_vb + h_kv * stride_vh

    m_i = float("-inf")
    l_i = 0.0
    acc = tl.zeros([HEAD_DIM], dtype=tl.float32)

    for start_n in range(kv_start, kv_end, BLOCK_N):
        offs_n = start_n + tl.arange(0, BLOCK_N)
        mask_n = offs_n < kv_end

        k = tl.load(k_base + offs_n[:, None] * stride_kn + offs_d[None, :] * stride_kd, mask=mask_n[:, None], other=0.0)
        v = tl.load(v_base + offs_n[:, None] * stride_vn + offs_d[None, :] * stride_vd, mask=mask_n[:, None], other=0.0)

        qk = tl.sum(q[None, :] * k, axis=1) * sm_scale
        qk = tl.where(mask_n, qk, float("-inf"))

        m_ij = tl.maximum(m_i, tl.max(qk, axis=0))
        p = tl.exp(qk - m_ij)
        alpha = tl.exp(m_i - m_ij)
        l_i = l_i * alpha + tl.sum(p, axis=0)
        acc = acc * alpha + tl.sum(p[:, None] * v, axis=0)
        m_i = m_ij

    mid_o = acc / l_i
    mid_lse = m_i + tl.log(l_i)

    tl.store(
        Mid_O + b * stride_mob + h_q * stride_moh + s * stride_mos + offs_d * stride_mod,
        mid_o,
    )
    tl.store(Mid_LSE + b * stride_mlb + h_q * stride_mlh + s * stride_mls, mid_lse)


@triton.jit
def _flash_decode_stage2(
    Mid_O, Mid_LSE, Out, SeqLens,
    stride_mob, stride_moh, stride_mos, stride_mod,
    stride_mlb, stride_mlh, stride_mls,
    stride_ob, stride_oh, stride_od,
    SPLIT_SIZE: tl.constexpr,
    NUM_SPLITS: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    b = tl.program_id(0)
    h_q = tl.program_id(1)

    seq_len = tl.load(SeqLens + b)
    active_splits = tl.cdiv(seq_len, SPLIT_SIZE)

    offs_s = tl.arange(0, NUM_SPLITS)
    offs_d = tl.arange(0, HEAD_DIM)
    mask_s = offs_s < active_splits

    lse_ptrs = Mid_LSE + b * stride_mlb + h_q * stride_mlh + offs_s * stride_mls
    lse = tl.load(lse_ptrs, mask=mask_s, other=float("-inf"))

    m_global = tl.max(lse, axis=0)
    weights = tl.exp(lse - m_global)
    weights = tl.where(mask_s, weights, 0.0)
    denom = tl.sum(weights, axis=0)

    o_ptrs = (
        Mid_O
        + b * stride_mob
        + h_q * stride_moh
        + offs_s[:, None] * stride_mos
        + offs_d[None, :] * stride_mod
    )
    mid_o = tl.load(o_ptrs, mask=mask_s[:, None], other=0.0)

    out = tl.sum(weights[:, None] * mid_o, axis=0) / denom
    tl.store(Out + b * stride_ob + h_q * stride_oh + offs_d * stride_od, out.to(Out.dtype.element_ty))
```

## Determinism and Fixed-Split Reduction

Notice that in `_flash_decode_stage2`, `NUM_SPLITS` is fixed per launch and `tl.sum` reduces across splits in a deterministic tree order. If `SPLIT_SIZE` is held constant across different batch sizes (rather than varying $S$ with $B$), Stage 1 and Stage 2 produce **batch-invariant**, bit-identical outputs regardless of how many other requests are co-scheduled in the batch—an essential property for reproducible serving and RL rollouts (see [Batch-Invariant Kernels](12-batch-invariant-kernels.md)).
