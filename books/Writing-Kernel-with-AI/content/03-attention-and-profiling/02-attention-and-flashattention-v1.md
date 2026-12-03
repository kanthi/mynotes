---
title: 'Attention: The Kernel That Ate the World & FlashAttention v1'
---

# Attention: The Kernel That Ate the World & FlashAttention v1

Scaled dot-product attention is the computational core of every Transformer:

$$\text{Attention}(Q, K, V) = \text{softmax}\left(\frac{QK^T}{\sqrt{d}}\right) V$$

where $Q, K, V \in \mathbb{R}^{N \times d}$ for sequence length $N$ and head dimension $d$ (typically $d \in \{64, 128\}$). On paper, the two matrix multiplications $S = QK^T$ and $O = PV$ perform $4 N^2 d$ FLOPs, which looks compute-bound for large $N$. In practice, standard materialized attention is severely **HBM-bandwidth bound**.

## Why Standard Attention Bottlenecks on HBM

Consider a standard PyTorch implementation that materializes the intermediate $N \times N$ matrices in HBM:

1. **Matmul 1**: Load $Q, K \in \mathbb{R}^{N \times d}$ from HBM, compute $S = QK^T / \sqrt{d}$, and **write $S \in \mathbb{R}^{N \times N}$ to HBM**.
2. **Causal Mask + Softmax**: Load $S$ from HBM, compute row-wise max $m_i$, exponentiate and sum $\ell_i$, normalize $P_{ij} = e^{S_{ij} - m_i} / \ell_i$, and **write $P \in \mathbb{R}^{N \times N}$ to HBM**. (Unfused PyTorch often makes 3–5 separate HBM round-trips for masking, softmax, and dropout.)
3. **Matmul 2**: Load $P \in \mathbb{R}^{N \times N}$ and $V \in \mathbb{R}^{N \times d}$ from HBM, compute $O = PV$, and write $O \in \mathbb{R}^{N \times d}$ to HBM.

Let's plug in concrete 2025–2026 numbers: batch size $B = 4$, $H = 32$ heads, sequence length $N = 8192$, head dim $d = 128$, in BF16/FP16 (2 bytes/element).
- A single $N \times N$ matrix per head has $8192^2 = 67.1 \times 10^6$ elements ($134.2\text{ MB}$).
- Across $B \times H = 128$ heads, **one** copy of $S$ or $P$ occupies **$17.18\text{ GB}$** of HBM—and standard attention reads and writes $N \times N$ tensors multiple times, totaling $> 68\text{ GB}$ of HBM traffic for a single layer!
- Meanwhile, the elementwise softmax and masking passes have an arithmetic intensity under $5\text{ FLOP/Byte}$, nearly **60x below** the H100 SXM ridge point ($295\text{ FLOP/Byte}$). The Tensor Cores sit idle while the memory bus thrashes.

![Comparison of standard attention writing O(N^2) S and P matrices to HBM versus FlashAttention fusing Q, K, V tiles in SRAM with online softmax rescaling.](../../images/diagram-flashattention-tiling.svg)

## The Tiling Obstruction: Softmax Couples Every Column

Matrix multiplication tiles trivially because addition is associative: you can accumulate partial sums of $QK^T$ across blocks of $d$ and write the result once. **Softmax does not tile trivially** because the denominator couples every column $j \in \{1, \dots, N\}$ in a row:

$$\text{softmax}(s_i)_j = \frac{e^{s_{ij} - m_i}}{\sum_{k=1}^{N} e^{s_{ik} - m_i}}, \qquad m_i = \max_{1 \le k \le N} s_{ik}$$

Subtracting $m_i$ is mandatory in FP16/BF16/FP32 to prevent `exp(s_ij)` from overflowing to `inf`. Because $m_i$ and $\ell_i = \sum_k e^{s_{ik} - m_i}$ depend on the *entire* row of $S$, a naive tiled kernel would have to wait for all $K$ blocks to finish before normalizing—forcing you back to storing $S$ in HBM.

## Deriving Online Softmax and Incremental Output Rescaling

The key insight behind FlashAttention (Dao et al., 2022, building on Milakov & Gimelshein's 2018 online normalizer) is that we can maintain a **running softmax state** $(m_i, \ell_i)$ and a **running output vector** $O_i$ as we stream blocks of $K_j, V_j$ through on-chip SRAM—never materializing $S$ or $P$ in HBM.

Suppose a row $s \in \mathbb{R}^N$ is partitioned into two contiguous blocks $s = [s^{(1)},\, s^{(2)}]$, with block-local statistics:

$$m^{(1)} = \max(s^{(1)}), \quad \ell^{(1)} = \sum_{k} e^{s^{(1)}_k - m^{(1)}}$$

$$m^{(2)} = \max(s^{(2)}), \quad \ell^{(2)} = \sum_{k} e^{s^{(2)}_k - m^{(2)}}$$

When block 2 arrives, the true maximum across $[s^{(1)}, s^{(2)}]$ is:

$$m_{\text{new}} = \max\left(m^{(1)},\, m^{(2)}\right)$$

We can rescale $\ell^{(1)}$ and $\ell^{(2)}$ to the new base $m_{\text{new}}$ without revisiting $s^{(1)}$:

$$\ell_{\text{new}} = e^{m^{(1)} - m_{\text{new}}}\,\ell^{(1)} + e^{m^{(2)} - m_{\text{new}}}\,\ell^{(2)}$$

Now extend this to the attention output $O_i \in \mathbb{R}^d$. After processing block 1, we hold the partial normalized output:

$$O^{(1)} = \frac{1}{\ell^{(1)}} \sum_{k \in B_1} e^{s^{(1)}_k - m^{(1)}} V_k$$

When block 2 arrives with local unnormalized exponentials $\tilde{P}^{(2)} = e^{s^{(2)} - m^{(2)}}$ and $V^{(2)}$, the exact combined output over $B_1 \cup B_2$ is:

$$O_{\text{new}} = \frac{1}{\ell_{\text{new}}} \left( e^{m^{(1)} - m_{\text{new}}}\,\ell^{(1)}\,O^{(1)} + e^{m^{(2)} - m_{\text{new}}}\,\tilde{P}^{(2)} V^{(2)} \right)$$

Notice that the update is **exact** (up to floating-point associativity) and requires only the previous scalars $(m^{(1)}, \ell^{(1)})$ and the $d$-dimensional vector $O^{(1)}$ in registers!

> [!TIP]
> In practice (and in FlashAttention-2+), keeping an **unnormalized** accumulator $\tilde{O}$ inside the inner loop avoids dividing by $\ell_{\text{new}}$ on every $K, V$ tile:
> $$\tilde{O}_{\text{new}} = e^{m_{\text{old}} - m_{\text{new}}}\,\tilde{O}_{\text{old}} + \tilde{P}^{(j)} V^{(j)}$$
> You divide once at the very end of the $K, V$ loop: $O = \tilde{O} / \ell_{\text{final}}$. This saves $O(N/B_c)$ divisions per row and reduces register pressure.

## FlashAttention v1 Algorithm and HBM I/O Complexity

Given on-chip SRAM capacity $M$ bytes per SM (e.g., 164 KB on A100, 228 KB on H100), FlashAttention chooses tile sizes $B_r \times d$ for $Q_i$ and $B_c \times d$ for $K_j, V_j$ such that all four active tiles ($Q_i, K_j, V_j$, and the $B_r \times B_c$ score tile $S_{ij}$) fit inside SRAM simultaneously:

$$B_c = \left\lceil \frac{M}{4 d \cdot \text{sizeof}(\text{dtype})} \right\rceil, \qquad B_r = \min\left(B_c,\, d\right)$$

The loop structure in FlashAttention v1 places $K_j, V_j$ in the outer loop and $Q_i$ in the inner loop (in v2, swapping them so $Q_i$ stays resident in registers eliminates repeated $O_i$ HBM reads/writes). Across the entire sequence:
- **HBM memory footprint** drops from $\Theta(N^2)$ to **$\Theta(Nd)$** (plus $\Theta(N)$ for the logsumexp vector $L_i = m_i + \log \ell_i$ needed by the backward pass).
- **HBM data movement** drops from $\Theta(N^2 + Nd)$ to:

$$\text{HBM Bytes} = \Theta\left(\frac{N^2 d^2}{M}\right)$$

For $d = 128$ in FP16 ($256$ bytes/row) and $M \approx 100\text{ KB}$ usable SRAM, $M / d^2$ reduces HBM traffic by roughly **8x–12x**, shifting attention from the memory-bandwidth ceiling straight onto the Tensor Core compute roof.

## Triton Implementation of Fused Forward Attention

Below is a complete, runnable Triton kernel implementing tiled fused attention with online softmax and optional causal masking:

```python
import math
import torch
import triton
import triton.language as tl


@triton.jit
def flash_attn_fwd_kernel(
    Q_ptr, K_ptr, V_ptr, O_ptr, L_ptr,
    stride_qb, stride_qh, stride_qm, stride_qk,
    stride_kb, stride_kh, stride_kn, stride_kk,
    stride_vb, stride_vh, stride_vn, stride_vk,
    stride_ob, stride_oh, stride_om, stride_ok,
    N_CTX, sm_scale,
    IS_CAUSAL: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_N: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    start_m = tl.program_id(0)
    off_hz = tl.program_id(1)
    # Program ID 1 indexes flattened (batch, head)
    q_offset = off_hz * stride_qh
    k_offset = off_hz * stride_kh
    v_offset = off_hz * stride_vh
    o_offset = off_hz * stride_oh

    offs_m = start_m * BLOCK_M + tl.arange(0, BLOCK_M)
    offs_n = tl.arange(0, BLOCK_N)
    offs_d = tl.arange(0, HEAD_DIM)

    # Load Q tile [BLOCK_M, HEAD_DIM] once and keep it in registers/SRAM
    q_ptrs = Q_ptr + q_offset + offs_m[:, None] * stride_qm + offs_d[None, :] * stride_qk
    q = tl.load(q_ptrs, mask=offs_m[:, None] < N_CTX, other=0.0)

    # Online softmax state in FP32 for numerical stability
    m_i = tl.full([BLOCK_M], float("-inf"), dtype=tl.float32)
    l_i = tl.zeros([BLOCK_M], dtype=tl.float32)
    acc = tl.zeros([BLOCK_M, HEAD_DIM], dtype=tl.float32)

    # Use log2(e) scaling so we can use hardware tl.exp2 (faster than exp)
    qk_scale = sm_scale * 1.4426950408889634

    hi = (start_m + 1) * BLOCK_M if IS_CAUSAL else N_CTX
    hi = tl.minimum(hi, N_CTX)

    for start_n in range(0, hi, BLOCK_N):
        cols = start_n + offs_n
        k_ptrs = K_ptr + k_offset + cols[None, :] * stride_kn + offs_d[:, None] * stride_kk
        v_ptrs = V_ptr + v_offset + cols[:, None] * stride_vn + offs_d[None, :] * stride_vk

        kT = tl.load(k_ptrs, mask=cols[None, :] < N_CTX, other=0.0)
        v = tl.load(v_ptrs, mask=cols[:, None] < N_CTX, other=0.0)

        # S_ij = Q_i @ K_j^T
        qk = tl.dot(q, kT) * qk_scale
        if IS_CAUSAL:
            causal_mask = offs_m[:, None] >= cols[None, :]
            qk = tl.where(causal_mask & (cols[None, :] < N_CTX), qk, float("-inf"))
        else:
            qk = tl.where(cols[None, :] < N_CTX, qk, float("-inf"))

        # Online softmax update
        m_ij = tl.maximum(m_i, tl.max(qk, axis=1))
        p = tl.exp2(qk - m_ij[:, None])
        alpha = tl.exp2(m_i - m_ij)

        l_i = l_i * alpha + tl.sum(p, axis=1)
        acc = acc * alpha[:, None] + tl.dot(p.to(v.dtype), v)
        m_i = m_ij

    # Final normalization once after the K, V loop
    acc = acc / l_i[:, None]
    lse = m_i + tl.log2(l_i)  # stored in base-2 log for backward recomputation

    o_ptrs = O_ptr + o_offset + offs_m[:, None] * stride_om + offs_d[None, :] * stride_ok
    tl.store(o_ptrs, acc.to(O_ptr.dtype.element_ty), mask=offs_m[:, None] < N_CTX)

    l_ptrs = L_ptr + off_hz * N_CTX + offs_m
    tl.store(l_ptrs, lse, mask=offs_m < N_CTX)
```

Notice two critical engineering details in this kernel:
1. **FP32 accumulators**: `m_i`, `l_i`, and `acc` remain in `tl.float32` across all iterations. Accumulating `acc` in FP16 across long sequences ($N \ge 4096$) loses precision rapidly.
2. **Base-2 exponential (`exp2`)**: NVIDIA SMs implement `MUFU.EX2` natively in hardware; `exp(x)` compiles to `x * log2(e)` followed by `MUFU.EX2`. Pre-multiplying `sm_scale` by $\log_2(e) \approx 1.44269504$ outside the inner loop saves an extra multiplication per element of $S_{ij}$.

## Backward Pass Recomputation

During training, backpropagating through $\text{softmax}(QK^T / \sqrt{d})V$ normally requires saving $S$ and $P$ ($\Theta(N^2)$ memory) from the forward pass. FlashAttention avoids this with **activation recomputation**:
- The forward pass stores only $O \in \mathbb{R}^{N \times d}$ and the logsumexp scalar $L_i = m_i + \log \ell_i \in \mathbb{R}^N$ per row.
- In the backward pass, each $K_j, V_j$ tile recomputes $S_{ij} = Q_i K_j^T / \sqrt{d}$ in SRAM and recovers exact probabilities in one operation:

$$P_{ij} = \exp\left(S_{ij} - L_i\right)$$

Even though recomputing $QK^T$ adds ~33% more FLOPs in the backward pass, eliminating the $O(N^2)$ HBM reads/writes makes the backward pass **2x–4x faster** in wall-clock time while keeping peak activation memory linear in sequence length $N$. For how these ideas evolved into warp-specialized Hopper (`wgmma` + TMA) and Blackwell (`tcgen05`) kernels, see [FlashAttention from Scratch: FA1 to FA3](../04-modern-frontier/01-flashattention-from-scratch-fa1-to-fa3.md).
