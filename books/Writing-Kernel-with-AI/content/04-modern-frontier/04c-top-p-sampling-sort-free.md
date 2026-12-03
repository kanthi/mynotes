---
title: Top-k and Top-p Sampling Without a Sort
---

# Top-k and Top-p Sampling Without a Sort

Modern LLMs use vocabularies of $V = 128{,}256$ (Llama 3) to $V = 151{,}936$ (Qwen 2.5/3) tokens. At the end of every decode step, the LM head produces a logit vector $z \in \mathbb{R}^V$ per request, and the sampler must draw a token from the truncated distribution defined by temperature $T$, top-$k$, and nucleus top-$p$. Naively calling `torch.sort(probs, descending=True)` on $150\text{K}$ elements per request launches multiple global-memory radix-sort passes, allocates $O(B \cdot V)$ temporary index buffers, and can take $100\text{–}300\,\mu\text{s}$—more than an entire Transformer layer.

![Sort-based top-p versus two sort-free formulations: probability-threshold binary search and dual-pivot rejection sampling.](../../images/diagram-top-p-sampling-strategies.svg)

## The Cost of Radix Sort at Decode Time

Given probabilities $p_i = \text{softmax}(z / T)_i$, **top-$p$ (nucleus) sampling** keeps the smallest set $\mathcal{S} \subseteq \{1, \dots, V\}$ such that:

$$
\sum_{i \in \mathcal{S}} p_i \ge p_{\text{top}}, \qquad \forall i \in \mathcal{S},\; \forall j \notin \mathcal{S}:\; p_i \ge p_j
$$

and renormalizes over $\mathcal{S}$ before drawing a sample. **Top-$k$ sampling** additionally restricts $|\mathcal{S}| \le k$.

A textbook `torch.sort` implementation performs:
1. Softmax kernel: reads $z$ ($V$ elements), writes $p$ ($V$ elements).
2. Radix sort (e.g., CUB `DeviceSegmentedRadixSort`): performs $4\text{–}8$ passes over 32-bit floats plus 32-bit indices, reading and writing $8 \times V$ bytes per pass in HBM.
3. Prefix sum (`cumsum`) + mask + renormalization + multinomial draw: another $3\text{–}4$ kernel launches and HBM round-trips.

At $B = 16$ and $V = 128{,}256$, the logit tensor is only $B \cdot V \cdot 2 = 4.1\text{ MB}$ in BF16—small enough that the entire sampling step should be limited by a single streaming read of $z$ ($\approx 1.2\,\mu\text{s}$ at $3.35\text{ TB/s}$ on H100). Instead, sort-based sampling spends $> 95\%$ of its time on HBM scatter/gather traffic and kernel launch overhead.

## Formulation 1: Binary Search on the Probability Threshold

Sorting $p_1, \dots, p_V$ is unnecessary because we only need a scalar **cutoff threshold** $\tau \in [0, 1]$ such that the kept set is $\mathcal{S}(\tau) = \{i : p_i \ge \tau\}$.

Define the retained probability mass as a monotonically non-increasing function of $\tau$:

$$
M(\tau) = \sum_{i=1}^{V} p_i \cdot \mathbb{1}[p_i \ge \tau]
$$

Because $M(0) = 1$, $M(\max_i p_i) \le 1$, and $M(\tau)$ is monotonic, we can locate the optimal threshold $\tau^*$ satisfying $M(\tau^*) \ge p_{\text{top}}$ via **binary search** on $\tau \in [0, p_{\max}]$:

- Each binary search step evaluates $M(\tau_{\text{mid}})$ using a single **parallel block-wide sum reduction** across the CTA's registers/shared memory—with **zero data movement** and **zero sorting**.
- For FP32 probabilities, 24–32 iterations of binary search converge to machine precision (or fewer if $M(\tau_{\text{mid}})$ stabilizes within $10^{-6}$).
- Alternatively, **radix-select / histogram bucketing** partitions $\log_2$ or IEEE-754 float bits into 256 or 1024 histogram bins in 1–2 passes, narrowing $\tau$ to a single bin before a final exact pass.

> [!NOTE]
> Tie-breaking matters when multiple tokens share the exact same probability $p_i = \tau^*$. Standard top-$p$ stops as soon as cumulative mass crosses $p_{\text{top}}$, whereas threshold-based top-$p$ includes all tokens with $p_i \ge \tau^*$ (or uses an auxiliary count of $p_i > \tau^*$ plus a partial quota at $p_i = \tau^*$). In practice, FP32 softmax logits rarely collide except on masked `-inf` tokens, which have $p_i = 0$ and are excluded by $\tau > 0$.

## Formulation 2: Dual-Pivot Rejection Sampling (FlashInfer-Style)

Even binary search requires computing `exp` for all $V$ logits (or caching $p_i$ in registers/SMEM, which exceeds the 256 KB register file when a CTA handles $V = 151{,}936$!). **Dual-pivot rejection sampling**, pioneered in FlashInfer, solves both top-$p$ and top-$k$ in $O(1)$ expected passes without sorting *and* without storing the full $V$-element probability array in shared memory.

The algorithm works directly on unnormalized or normalized probabilities $p_i$:

1. Draw a uniform random number $u \sim \text{Uniform}(0, 1)$ *first* (before filtering!).
2. Maintain a candidate lower bound $\text{low} = 0$, upper bound $\text{high} = p_{\max}$, and a current pivot $c = \text{pivot}(\text{low}, \text{high})$.
3. In one parallel streaming pass over $i = 1, \dots, V$:
   - Accumulate $M_{>c} = \sum_{p_i > c} p_i$ (the mass strictly above $c$) and count $N_{>c} = \sum_{p_i > c} 1$.
   - Simultaneously track a candidate token inside $(c, \text{high}]$ via Gumbel-max or reservoir/prefix-sum selection.
4. Check the acceptance condition:
   - If $M_{>c} > p_{\text{top}}$ (or $N_{>c} > k$): the threshold must be higher, so set $\text{low} \leftarrow c$ and repeat.
   - If $M_{>c} < p_{\text{top}}$ and the sampled value $u \cdot p_{\text{top}}$ falls inside the confirmed mass $M_{>c}$: **accept immediately and terminate**!
   - Otherwise, tighten $\text{high} \leftarrow c$ (or sample from the boundary band) and iterate.

Because LLM output distributions are heavily peaked (often 1–10 tokens hold $> 90\%$ of the probability mass), dual-pivot rejection sampling typically terminates in **1 to 3 passes** over the logits.

## Fused Top-k + Top-p with Online Softmax

To avoid materializing a $[B, V]$ FP32 `probs` tensor in HBM, a sort-free sampler fuses **online softmax** with **threshold search**:

1. **Pass 1 (Streaming Max & Sum)**: One thread block (or cooperative split-V grid) per batch row streams $z_i / T$ in vectorized `float4` / `bfloat162` loads, computing $m = \max_i (z_i / T)$ and $Z = \sum_i \exp(z_i / T - m)$ in registers.
2. **Pass 2+ (Threshold / Pivot Search)**: If $V$ fits across the CTA's threads (e.g., $1024$ threads $\times$ $128$ elements/thread $= 131{,}072$ elements), each thread keeps its own `p_local` chunk in registers (or recomputes $\exp(z_i/T - m) / Z$ if register-constrained) and runs the threshold search entirely in registers + warp-shuffle reductions.
3. **Final Pass (Inverse-CDF Draw)**: Once $\tau^*$ is found, a single pass computes the renormalized cumulative sum over $\{i : p_i \ge \tau^*\}$ (or uses the **Gumbel-max trick** over masked logits: $\arg\max_{i: p_i \ge \tau^*} \left(\log p_i - \log(-\log u_i)\right)$).

> [!TIP]
> The Gumbel-max trick turns inverse-CDF sampling into a **pure parallel `argmax` reduction**: for each kept token $i \in \mathcal{S}(\tau^*)$, draw $u_i \sim \text{Uniform}(0, 1)$ via a stateless counter-based RNG (Philox), compute $g_i = \log p_i - \log(-\log u_i)$, and take $\arg\max_i g_i$. There is no sequential prefix sum needed to sample from $\mathcal{S}(\tau^*)$!

## Triton Implementation: Parallel Threshold Search Top-p Kernel

The following Triton kernel implements fused softmax + binary-search threshold top-$p$ + Gumbel-max sampling in a single kernel launch per batch, with zero sorting and zero HBM writes for intermediate probabilities:

```python
import triton
import triton.language as tl

@triton.jit
def top_p_sample_kernel(
    logits_ptr,         # [B, V]
    out_tokens_ptr,     # [B]
    stride_b,
    V: tl.constexpr,
    temperature,
    top_p,
    seed,
    BLOCK_V: tl.constexpr,
    SEARCH_STEPS: tl.constexpr = 24,
):
    row = tl.program_id(0)
    row_ptr = logits_ptr + row * stride_b

    # Pass 1: online max and sum(exp) across V in chunks of BLOCK_V
    m_i = -float("inf")
    l_i = 0.0
    for start in range(0, V, BLOCK_V):
        offs = start + tl.arange(0, BLOCK_V)
        mask = offs < V
        z = tl.load(row_ptr + offs, mask=mask, other=-float("inf")).to(tl.float32)
        z = z / temperature
        m_chunk = tl.max(z, axis=0)
        m_new = tl.maximum(m_i, m_chunk)
        l_i = l_i * tl.exp(m_i - m_new) + tl.sum(tl.where(mask, tl.exp(z - m_new), 0.0), axis=0)
        m_i = m_new

    inv_l = 1.0 / l_i

    # Pass 2: binary search for probability threshold tau in [0, 1]
    low = 0.0
    high = 1.0
    for _ in range(SEARCH_STEPS):
        mid = 0.5 * (low + high)
        mass = 0.0
        for start in range(0, V, BLOCK_V):
            offs = start + tl.arange(0, BLOCK_V)
            mask = offs < V
            z = tl.load(row_ptr + offs, mask=mask, other=-float("inf")).to(tl.float32)
            p = tl.exp(z / temperature - m_i) * inv_l
            mass += tl.sum(tl.where(mask & (p >= mid), p, 0.0), axis=0)
        # If retained mass >= top_p, we can raise the threshold
        if mass >= top_p:
            low = mid
        else:
            high = mid

    tau = low

    # Pass 3: Gumbel-max over {i : p_i >= tau}
    best_score = -float("inf")
    best_idx = 0
    for start in range(0, V, BLOCK_V):
        offs = start + tl.arange(0, BLOCK_V)
        mask = offs < V
        z = tl.load(row_ptr + offs, mask=mask, other=-float("inf")).to(tl.float32)
        log_p = (z / temperature - m_i) - tl.log(l_i)
        p = tl.exp(log_p)
        keep = mask & (p >= tau)

        u = tl.rand(seed, row * V + offs)
        u = tl.maximum(u, 1e-12)
        gumbel = -tl.log(-tl.log(u))
        score = tl.where(keep, log_p + gumbel, -float("inf"))

        chunk_max = tl.max(score, axis=0)
        if chunk_max > best_score:
            best_score = chunk_max
            best_idx = start + tl.argmax(score, axis=0)

    tl.store(out_tokens_ptr + row, best_idx)
```

In production C++/CUDA kernels (such as FlashInfer's `TopPSamplingFromProb` or vLLM's FlashInfer backend), the `for start in range(0, V, BLOCK_V)` loop is further optimized by either caching the `exp` values in SMEM/registers when $B$ is small (launching multiple CTAs per row with split-$V$ reduction) or using dual-pivot rejection sampling so the loop exits after just 1–3 passes instead of 24 binary-search iterations.
