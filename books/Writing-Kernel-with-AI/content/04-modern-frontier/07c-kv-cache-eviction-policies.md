---
title: 'KV-Cache Eviction: Sinks, Windows and Heavy Hitters on a Real Model'
---

# KV-Cache Eviction: Sinks, Windows and Heavy Hitters on a Real Model

Unlike hybrid sliding-window architectures that fix cache capacity at training time, **KV-cache eviction** enforces a hard per-layer memory budget $B \ll N$ on an already-trained standard global-attention model. Every time a new token is decoded past capacity $B$, the runtime must choose which existing KV entries to discard. Evicting the wrong tokens causes immediate perplexity collapse; retaining the right $B$ entries preserves long-context coherence at a fraction of the memory footprint.

![Three eviction policies at budget B: pure recency window, attention sinks plus recency window, and H2O heavy hitters plus a recent window.](../../images/diagram-kv-eviction-policies.svg)

## Why Naive Window Eviction Collapses: Attention Sinks

Consider a causal head at step $t$ with softmax attention weights:

$$\alpha_{t, j} = \frac{\exp(q_t^\top k_j / \sqrt{d_h})}{\sum_{u=0}^{t} \exp(q_t^\top k_u / \sqrt{d_h})}, \qquad \sum_{j=0}^{t} \alpha_{t, j} = 1$$

Because the softmax weights must sum to $1$, a head has no built-in "no-op" output when the current query $q_t$ does not strongly match any content token. In trained transformers, the model learns to route this excess probability mass onto the **initial tokens** (typically tokens $0, 1, 2, 3$, starting with `<bos>`), whose keys align to act as a high-logit, low-value-norm **attention sink**.

If a pure recency window of size $B$ evicts token $0$ once $t \ge B$, the denominator $\sum_{u} \exp(s_{t,u})$ drops abruptly, redistributing large probability mass across content tokens that were never trained to absorb it. Perplexity spikes immediately—often from $\sim 5$ to $> 1000$ within a few dozen tokens past $B$.

## Three Eviction Policies at Budget $B$

Let $B$ be the fixed slot budget per KV head. Three policies dominate production and research systems:

1. **Pure Window**: keep the most recent $B$ tokens $[t - B + 1,\, t]$. Fails as soon as $t \ge B$ because attention sinks are evicted.
2. **Sinks + Window (StreamingLLM)**: pin the first $B_{\text{sink}}$ tokens (commonly $B_{\text{sink}} = 4$) permanently, and use the remaining $B - B_{\text{sink}}$ slots as a rolling recency window. This stabilizes perplexity indefinitely across millions of tokens, though it forgets middle-context facts once they leave the window.
3. **Heavy-Hitter Oracle (H2O)**: partition $B$ into three regions:

$$B = B_{\text{sink}} + B_{\text{hh}} + B_{\text{recent}}$$

Here, $B_{\text{sink}}$ pins initial sink tokens, $B_{\text{recent}}$ preserves local syntax and recent context, and $B_{\text{hh}}$ retains the top-$B_{\text{hh}}$ middle tokens ranked by **cumulative attention score**:

$$S_j(t) = \sum_{\tau = j}^{t} \alpha_{\tau, j}$$

Empirically, cumulative attention follows a power-law distribution: a small fraction of tokens (entities, structural headers, key constants) receive the vast majority of attention across future steps, while >90% of tokens can be evicted with minimal accuracy loss.

> [!NOTE]
> **GQA Group Aggregation**: In Grouped-Query Attention (e.g., $H_q = 32$ query heads sharing $H_{kv} = 8$ KV heads, group size $G = 4$), eviction decisions happen at the **KV-head** granularity. The importance score of slot $j$ in KV head $h_{kv}$ must be aggregated across all query heads in its group:
> $$S^{\text{GQA}}_{h_{kv}, j}(t) = \sum_{h_q \in \mathcal{G}(h_{kv})} \alpha_{h_q, t, j}$$
> Dropping a KV slot affects all $G$ query heads simultaneously.

### Concrete Budget Example

For a Llama-3-8B-style layer ($H_q = 32, H_{kv} = 8, d_h = 128$, BF16) with budget $B = 1024$ tokens ($B_{\text{sink}} = 4$, $B_{\text{hh}} = 508$, $B_{\text{recent}} = 512$):

- Full cache at $N = 32{,}768$ tokens per layer: $2 \times 32{,}768 \times 8 \times 128 \times 2 = 128\text{ MiB}$.
- Evicted cache at $B = 1024$ tokens per layer: $2 \times 1024 \times 8 \times 128 \times 2 = 4.0\text{ MiB}$ ($32\times$ reduction).

### SnapKV: Prefill-Time Observation Window

Tracking $S_j(t)$ during prefill is expensive because FlashAttention never materializes the $N \times N$ attention matrix. **SnapKV** avoids per-token prefill tracking by using only the last $W_{\text{obs}}$ prompt tokens (e.g., $W_{\text{obs}} = 32$) as an observation window at the end of prefill, applying 1D max/avg pooling over neighboring key scores to preserve local phrase structure, and selecting the top-$B_{\text{hh}}$ prefix positions in a single $O(W_{\text{obs}} \cdot N)$ pass.

## Kernel Design: Recovering Attention Scores Without Materializing $N^2$

During decode, FlashAttention computes online softmax in SRAM and discards the unnormalized probabilities $p_j = \exp(s_j - m)$ once `acc` is updated. To maintain H2O scores $S_j(t)$ without falling back to an unfused $O(N)$ materialization of `scores` in HBM, notice that online softmax already produces the exact global log-sum-exp $\text{LSE} = m_{\text{final}} + \log(\ell_{\text{final}})$ at the end of the KV loop.

Given $\text{LSE}_{h_q}$ for each query head, the exact attention probability for any KV slot $j$ is:

$$\alpha_{h_q, j} = \exp\left(\frac{q_{h_q}^\top k_j}{\sqrt{d_h}} - \text{LSE}_{h_q}\right)$$

A fused epilogue (or lightweight second pass when $B$ is small enough to stay in L2 cache) accumulates $\alpha_{h_q, j}$ directly into `score[b, h_kv, j]` using `tl.atomic_add` across the $G$ query heads in each GQA group:

```python
import triton
import triton.language as tl


@triton.jit
def _h2o_decode_score_update(
    Q, K_cache, LSE, Scores,
    stride_qb, stride_qh, stride_qd,
    stride_kb, stride_kh, stride_ks, stride_kd,
    stride_lb, stride_lh,
    stride_sb, stride_sh, stride_ss,
    active_len,
    sm_scale,
    G: tl.constexpr,
    BLOCK_N: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    b = tl.program_id(0)
    h_q = tl.program_id(1)
    pid_n = tl.program_id(2)
    h_kv = h_q // G

    offs_d = tl.arange(0, HEAD_DIM)
    offs_n = pid_n * BLOCK_N + tl.arange(0, BLOCK_N)
    mask_n = offs_n < active_len

    q = tl.load(Q + b * stride_qb + h_q * stride_qh + offs_d * stride_qd)
    lse = tl.load(LSE + b * stride_lb + h_q * stride_lh)

    k_ptrs = K_cache + b * stride_kb + h_kv * stride_kh + offs_n[:, None] * stride_ks + offs_d[None, :] * stride_kd
    k = tl.load(k_ptrs, mask=mask_n[:, None], other=0.0)

    logits = tl.sum(q[None, :] * k, axis=1) * sm_scale
    probs = tl.exp(logits - lse)
    probs = tl.where(mask_n, probs, 0.0)

    s_ptrs = Scores + b * stride_sb + h_kv * stride_sh + offs_n * stride_ss
    tl.atomic_add(s_ptrs, probs, mask=mask_n)
```

## Slot Management and RoPE Invariance

When an entry in the heavy-hitter region is evicted, we do **not** shift all subsequent keys in memory ($O(B \cdot d_h)$ copy). Instead:

1. **In-place slot overwrite**: Track the logical position `pos[b, h_kv, slot]` and cumulative score `scores[b, h_kv, slot]`. When a new token exits the recent window and enters the heavy-hitter candidate pool, find the minimum-score slot in the non-sink, non-recent set via a warp/block `argmin` reduction and overwrite it in place.
2. **Post-RoPE keys**: Because keys are stored **after** RoPE rotation ($k_p = R_{\Theta, p} \tilde{k}_p$), every retained key already encodes its original absolute position $p$. Evicting middle slots leaves gaps in logical position space, yet the inner product $q_t^\top k_p = \tilde{q}_t^\top R_{\Theta, p - t} \tilde{k}_p$ still sees the exact true relative distance $t - p$.

> [!IMPORTANT]
> Never re-index or re-apply RoPE to compacted/evicted keys using their physical buffer index. Doing so corrupts the relative distances between retained heavy hitters and the current query token.
