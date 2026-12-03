---
title: 'Fused linear cross-entropy: training without the logits tensor'
---

# Fused linear cross-entropy: training without the logits tensor

Modern LLMs have expanded vocabulary sizes from $32{,}000$ (Llama 2) to $128{,}256$ (Llama 3) and $151{,}936$–$256{,}000$ (Qwen / Gemma). At these vocabulary sizes, the final language-modeling head $Z = H W^\top$ and cross-entropy loss dominate peak activation memory during training. Fused linear cross-entropy eliminates the materialization of the full $N \times V$ logits tensor—either by chunking along the token dimension $N$ and discarding each chunk's logits immediately after computing its gradients, or by tiling both $N$ and $V$ in SRAM so the logits tensor never touches HBM at all.

![Fused linear cross-entropy: the naive path materialises an N by V logits tensor and re-reads it in backward; the fused path walks C-row chunks and turns each chunk into its loss and gradients immediately](../../images/diagram-fused-linear-cross-entropy.svg)

## The Vocabulary Memory Wall

Let $H \in \mathbb{R}^{N \times d}$ be the final hidden states (where $N = B \cdot S$ is the flattened token count), $W \in \mathbb{R}^{V \times d}$ be the LM head projection weights, and $y \in \{0, \dots, V-1\}^N$ be the target token IDs.

In a standard PyTorch implementation (`loss = F.cross_entropy(F.linear(H, W), y)`), autograd saves `logits = H @ W.T` of shape $(N, V)$ for the backward pass, and `F.cross_entropy` casts it to `float32` for numerically stable log-sum-exp. For $B = 4$, $S = 8192$ ($N = 32{,}768$), and $V = 128{,}256$:

$$\text{Memory}(Z_{\text{fp32}}) = 32{,}768 \times 128{,}256 \times 4\text{ bytes} \approx 16.81\text{ GB}$$

During the backward pass, computing $\nabla_Z L = g (p - e_y)$ allocates another $16.81\text{ GB}$ (or $8.40\text{ GB}$ in `bf16`) alongside the saved logits, pushing the LM head alone past $25$–$33\text{ GB}$ of HBM—often larger than all transformer layer activations combined.

## Forward and Backward Derivation

For each valid token $i \in \{0, \dots, N-1\}$ (excluding masked tokens where $y_i = \text{ignore\_index}$), let $z_i = W h_i \in \mathbb{R}^V$. The numerically stable cross-entropy loss is:

$$\ell_i = -z_{i, y_i} + m_i + \log \sum_{j=0}^{V-1} \exp(z_{i, j} - m_i), \qquad m_i = \max_{0 \le j < V} z_{i, j}$$

With mean reduction over $N_{\text{valid}}$ unmasked tokens, $L = \frac{1}{N_{\text{valid}}} \sum_{i : y_i \neq \text{ignore}} \ell_i$, the upstream scalar gradient per token is $g_i = \frac{1}{N_{\text{valid}}}$ (and $0$ if masked). Differentiating with respect to $z_{i, j}$:

$$p_{i, j} = \frac{\exp(z_{i, j} - m_i)}{\sum_{k=0}^{V-1} \exp(z_{i, k} - m_i)}, \qquad \frac{\partial L}{\partial z_{i, j}} = g_i \left(p_{i, j} - \mathbb{I}[j = y_i]\right)$$

By the chain rule, the parameter and activation gradients are:

$$\nabla_H L = \left(\frac{\partial L}{\partial Z}\right) W, \qquad \nabla_W L = \left(\frac{\partial L}{\partial Z}\right)^\top H$$

Observe that $\nabla_H L$ and $\nabla_W L$ are **additive across token rows**: partitioning $H$ and $y$ into $K = \lceil N / C \rceil$ chunks of $C$ rows each produces exact, independent contributions to $\ell$, $\nabla_{H_c} L$, and $\nabla_W L$ without needing any cross-chunk communication.

## C-Row Chunked Fused Linear Cross-Entropy

The chunked algorithm (used in Liger Kernel and Triton fused cross-entropy) walks $N$ in chunks of $C$ rows (typically $C = 1024$ or $2048$):

1. Materialize only the small slice $Z_c = H_c W^\top \in \mathbb{R}^{C \times V}$ (for $C = 1024, V = 128{,}256$ in `bf16`, only $262\text{ MB}$ instead of $16.81\text{ GB}$).
2. Run a single fused Triton kernel over $Z_c$ that computes the online log-sum-exp, accumulates the chunk's scalar loss $\sum_{i \in c} \ell_i$, and **overwrites $Z_c$ in-place** with $\frac{\partial L}{\partial Z_c}$!
3. Immediately compute $\nabla_{H_c} L = \left(\frac{\partial L}{\partial Z_c}\right) W$ and accumulate $\nabla_W L \mathrel{+}= \left(\frac{\partial L}{\partial Z_c}\right)^\top H_c$, then free $Z_c$ before moving to chunk $c + 1$.

Because `Z_c` is overwritten in-place and freed inside the loop, peak logits memory drops from $O(NV)$ to $O(CV)$, and all three operations execute inside a custom `torch.autograd.Function` so `Z_c` is never retained in the autograd graph.

```python
import torch
import triton
import triton.language as tl


@triton.jit
def fused_ce_inplace_kernel(
    Z_ptr,          # (C, V) logits buffer, overwritten in-place with dZ
    Y_ptr,          # (C,) target indices
    loss_ptr,       # (C,) per-token loss output
    stride_z_row,
    V: tl.constexpr,
    N_valid,
    ignore_index: tl.constexpr,
    BLOCK_V: tl.constexpr,
):
    row = tl.program_id(0)
    y = tl.load(Y_ptr + row)
    z_row_ptr = Z_ptr + row * stride_z_row

    if y == ignore_index:
        for v_start in range(0, V, BLOCK_V):
            offs = v_start + tl.arange(0, BLOCK_V)
            tl.store(z_row_ptr + offs, 0.0, mask=offs < V)
        tl.store(loss_ptr + row, 0.0)
        return

    # Pass 1: online max and sum-exp across vocabulary V
    m_i = -float("inf")
    d_i = 0.0
    for v_start in range(0, V, BLOCK_V):
        offs = v_start + tl.arange(0, BLOCK_V)
        z = tl.load(z_row_ptr + offs, mask=offs < V, other=-float("inf")).to(tl.float32)
        m_new = tl.maximum(m_i, tl.max(z, axis=0))
        d_i = d_i * tl.exp(m_i - m_new) + tl.sum(tl.exp(z - m_new), axis=0)
        m_i = m_new

    lse = m_i + tl.log(d_i)
    z_target = tl.load(z_row_ptr + y).to(tl.float32)
    tl.store(loss_ptr + row, lse - z_target)

    # Pass 2: overwrite Z_c in-place with dL/dZ = (softmax(z) - one_hot(y)) / N_valid
    inv_n = 1.0 / N_valid
    for v_start in range(0, V, BLOCK_V):
        offs = v_start + tl.arange(0, BLOCK_V)
        mask = offs < V
        z = tl.load(z_row_ptr + offs, mask=mask, other=-float("inf")).to(tl.float32)
        p = tl.exp(z - lse)
        grad = tl.where(offs == y, p - 1.0, p) * inv_n
        tl.store(z_row_ptr + offs, grad.to(Z_ptr.dtype.element_ty), mask=mask)
```

> [!IMPORTANT]
> Computing `loss` and `dZ` in a single `torch.autograd.Function.forward` pass requires care when `H` and `W` are used in `backward`. In practice, `forward` computes `dH` and `dW` immediately while walking the $C$-row chunks, stores `(dH, dW)` in `ctx` (or only computes `loss` in `forward` and recomputes $Z_c = H_c W^\top$ in `backward` if memory is tighter than compute). Computing `dH` and `dW` during `forward` avoids a second pass over $H$ and $W$, while recomputing $Z_c$ in `backward` saves holding `dW` when doing gradient accumulation across micro-batches.

## Zero-Logit Materialization: Cut Cross-Entropy (CCE)

Even $O(CV)$ memory can be eliminated completely using 2D tiling across both $N$ and $V$ in SRAM (Apple's **Cut Cross-Entropy**, 2024–2025):

- **Forward**: Tile $H$ into $(C_N, d)$ and $W$ into $(C_V, d)$ blocks. Multiply $H_{c_n} W_{c_v}^\top$ in Tensor Core registers, update per-token running `(m_i, lse_i)` via online softmax in SRAM, and look up $z_{i, y_i} = \langle h_i, w_{y_i} \rangle$ directly via an indexed dot product. Only $O(N)$ scalars (`lse_i`, `loss_i`) are written to HBM—**zero** logits bytes ever touch HBM.
- **Backward**: Using the saved `lse_i` vector, recompute $Z_{c_n, c_v} = H_{c_n} W_{c_v}^\top$ in SRAM, compute $\frac{\partial L}{\partial Z_{c_n, c_v}} = g_i \left(\exp(Z_{c_n, c_v} - \text{lse}_i) - \mathbb{I}[j = y_i]\right)$ in registers, and immediately contract with $W_{c_v}$ and $H_{c_n}$ to accumulate $\nabla_H L$ and $\nabla_W L$.

| Method | Peak Logits HBM ($N=32\text{k}, V=128\text{k}$) | Extra Compute | Best Fit |
| :--- | :--- | :--- | :--- |
| **PyTorch `F.linear` + `F.cross_entropy`** | $\approx 25$–$33\text{ GB}$ | $1\times$ | Small $V$ ($\le 32\text{k}$) |
| **$C$-Row Chunked (Triton in-place)** | $\approx 262\text{ MB}$ ($C = 1024$, `bf16`) | $1\times$ (if `dH, dW` in fwd) or $1.3\times$ (recompute) | General drop-in (`Liger` style) |
| **Cut Cross-Entropy (2D SRAM-tiled)** | $0\text{ MB}$ (only $O(N)$ `lse` scalars) | $\approx 1.3\times$ (recomputes $H W^\top$ in bwd) | Extreme $N$ or $V \ge 128\text{k}$ |

By fusing the projection and softmax reduction at the chunk or tile boundary, vocabulary size ceases to be an activation-memory bottleneck, allowing larger micro-batches and longer context lengths on the same GPU memory budget.
