---
title: 'Hybrid Sliding-Window + Global Attention: Kernels and KV Cache Layout'
---

# Hybrid Sliding-Window + Global Attention: Kernels and KV Cache Layout

Standard causal self-attention scales quadratically in compute ($O(N^2 d)$) and linearly in KV-cache memory ($O(N)$ per layer) as sequence length $N$ grows. At $N = 131{,}072$ tokens, a 36-layer model with $H_{kv} = 8$ KV heads, head dimension $d_h = 128$, and BF16 weights requires:

$$M_{\text{KV, global}} = 2 \times 36 \times 131{,}072 \times 8 \times 128 \times 2\text{ bytes} = 19{,}327{,}352{,}832\text{ bytes} = 18.0\text{ GiB}$$

for a single request. Sliding-window attention (SWA) restricts each query at position $q$ to attend only to keys in $[ \max(0, q - W + 1),\, q ]$, capping the per-layer KV cache at $W$ slots and reducing prefill FLOPs to $O(N W d)$. Stacking $L_{\text{local}}$ SWA layers expands the theoretical receptive field to $L_{\text{local}} \cdot W$, yet pure SWA degrades on exact long-range retrieval tasks where information must cross more than $L_{\text{local}} \cdot W$ tokens without dilution. Production architectures (such as Gemma 2/3 and interleaved Mistral/Llama-4 variants) resolve this with a **hybrid schedule**: most layers use local sliding-window attention with small $W$, while periodic global layers (for example, a $5:1$ local-to-global ratio) retain full-context attention.

Under a $5:1$ ratio on the 36-layer model above ($30$ local layers with $W = 4096$, $6$ global layers with $N = 131{,}072$):

$$M_{\text{KV, hybrid}} = \underbrace{2 \times 30 \times 4096 \times 8 \times 128 \times 2}_{0.469\text{ GiB}} + \underbrace{2 \times 6 \times 131{,}072 \times 8 \times 128 \times 2}_{3.0\text{ GiB}} = 3.469\text{ GiB}$$

This cuts KV-cache memory by $5.19\times$ ($18.0\text{ GiB} \to 3.469\text{ GiB}$) while preserving exact global routing every sixth layer.

![Left panel shows causal sliding-window attention tiles forming a diagonal band where interior tiles need no mask, diagonal and window-edge tiles require elementwise masking, and out-of-band tiles are skipped by loop bounds; right panel shows a 5:1 hybrid architecture with a fixed ring buffer of W slots in local layers and an unbounded growing cache in global layers.](../../images/diagram-sliding-window-hybrid-attention.svg)

## Prefill Kernel: Banded Tiling and Mask Elimination

In prefill, queries and keys both have length $N$. Partitioning $Q$ into blocks of size $B_r$ and $K, V$ into blocks of size $B_c$ yields a 2D tile grid of size $\lceil N / B_r \rceil \times \lceil N / B_c \rceil$. For query tile $i$ covering row indices $q \in [q_{\text{start}},\, q_{\text{end}}]$ where $q_{\text{start}} = i B_r$ and $q_{\text{end}} = \min(N, (i+1)B_r) - 1$, every valid key index $k$ must satisfy:

$$\max(0,\, q_{\text{start}} - W + 1) \le k \le q_{\text{end}}$$

Any key tile $j$ covering $[k_{\text{start}},\, k_{\text{end}}] = [j B_c,\, \min(N, (j+1)B_c) - 1]$ falls into one of three regimes:

1. **Skipped (out-of-band)**: $k_{\text{end}} < q_{\text{start}} - W + 1$ or $k_{\text{start}} > q_{\text{end}}$. These tiles are never loaded by the inner loop.
2. **Unmasked interior**: $k_{\text{start}} \ge q_{\text{end}} - W + 1$ and $k_{\text{end}} \le q_{\text{start}}$. Every $(q, k)$ pair in the tile satisfies $0 \le q - k < W$, so the kernel runs pure matrix multiplications and online softmax with zero mask overhead.
3. **Masked boundary**: tiles intersecting the causal diagonal ($k_{\text{end}} > q_{\text{start}}$) or the window left edge ($k_{\text{start}} < q_{\text{end}} - W + 1$). These require an elementwise predicate `(q >= k) & (q - k < W)` before softmax.

Letting $j_{\min} = \lfloor \max(0,\, q_{\text{start}} - W + 1) / B_c \rfloor$ and $j_{\max} = \lfloor q_{\text{end}} / B_c \rfloor$, the total number of active key tiles per query row block is at most $\lceil (B_r + W - 1) / B_c \rceil + 1$. For $N = 65{,}536$, $W = 4096$, and $B_r = B_c = 64$, each query block visits at most $65$ key blocks out of $1024$—a $15.8\times$ reduction in HBM traffic and Tensor Core FLOPs compared to dense causal prefill.

> [!TIP]
> Split the key-tile loop into three contiguous ranges: a small masked left-edge range, a wide unmasked interior range, and a small masked diagonal range. Avoiding branch divergence and mask-generation instructions in the interior loop recovers nearly 100% of peak Tensor Core throughput on Hopper and Blackwell.

### Triton Sliding-Window Prefill Kernel

The following Triton kernel implements banded causal sliding-window attention with explicit loop bounds and unmasked interior execution:

```python
import triton
import triton.language as tl


@triton.jit
def _swa_prefill_fwd(
    Q, K, V, Out,
    stride_qb, stride_qh, stride_qm, stride_qk,
    stride_kb, stride_kh, stride_kn, stride_kk,
    stride_vb, stride_vh, stride_vn, stride_vk,
    stride_ob, stride_oh, stride_om, stride_ok,
    N, W,
    sm_scale,
    H_q: tl.constexpr,
    H_kv: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_N: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    pid_m = tl.program_id(0)
    pid_bh = tl.program_id(1)
    b = pid_bh // H_q
    h_q = pid_bh % H_q
    h_kv = h_q // (H_q // H_kv)

    q_start = pid_m * BLOCK_M
    offs_m = q_start + tl.arange(0, BLOCK_M)
    offs_d = tl.arange(0, HEAD_DIM)

    q_ptrs = Q + b * stride_qb + h_q * stride_qh + offs_m[:, None] * stride_qm + offs_d[None, :] * stride_qk
    q = tl.load(q_ptrs, mask=offs_m[:, None] < N, other=0.0)

    k_base = K + b * stride_kb + h_kv * stride_kh
    v_base = V + b * stride_vb + h_kv * stride_vh

    # Compute exact key-block bounds for the sliding window [q - W + 1, q]
    q_end = tl.minimum(q_start + BLOCK_M - 1, N - 1)
    k_lo_idx = tl.maximum(0, q_start - W + 1)
    block_lo = k_lo_idx // BLOCK_N
    block_hi = q_end // BLOCK_N

    # Interior blocks have k_start >= q_end - W + 1 and k_end <= q_start
    inner_lo_idx = tl.maximum(0, q_end - W + 1)
    inner_block_lo = (inner_lo_idx + BLOCK_N - 1) // BLOCK_N
    inner_block_hi = (q_start // BLOCK_N) - 1

    m_i = tl.full([BLOCK_M], float("-inf"), dtype=tl.float32)
    l_i = tl.zeros([BLOCK_M], dtype=tl.float32)
    acc = tl.zeros([BLOCK_M, HEAD_DIM], dtype=tl.float32)

    for j in range(block_lo, block_hi + 1):
        k_start = j * BLOCK_N
        offs_n = k_start + tl.arange(0, BLOCK_N)

        k_ptrs = k_base + offs_n[None, :] * stride_kn + offs_d[:, None] * stride_kk
        v_ptrs = v_base + offs_n[:, None] * stride_vn + offs_d[None, :] * stride_vk
        k = tl.load(k_ptrs, mask=offs_n[None, :] < N, other=0.0)
        v = tl.load(v_ptrs, mask=offs_n[:, None] < N, other=0.0)

        qk = tl.dot(q, k) * sm_scale

        # Apply mask only on boundary blocks (left window edge or causal diagonal)
        is_inner = (j >= inner_block_lo) & (j <= inner_block_hi)
        if not is_inner:
            diff = offs_m[:, None] - offs_n[None, :]
            valid = (offs_n[None, :] < N) & (diff >= 0) & (diff < W)
            qk = tl.where(valid, qk, float("-inf"))

        m_ij = tl.maximum(m_i, tl.max(qk, axis=1))
        p = tl.exp(qk - m_ij[:, None])
        alpha = tl.exp(m_i - m_ij)
        l_i = l_i * alpha + tl.sum(p, axis=1)
        acc = acc * alpha[:, None] + tl.dot(p.to(v.dtype), v)
        m_i = m_ij

    out = acc / l_i[:, None]
    o_ptrs = Out + b * stride_ob + h_q * stride_oh + offs_m[:, None] * stride_om + offs_d[None, :] * stride_ok
    tl.store(o_ptrs, out.to(Out.dtype.element_ty), mask=offs_m[:, None] < N)
```

Notice that `is_inner` is uniform across all threads in the CTA (`j`, `inner_block_lo`, and `inner_block_hi` are scalar loop/block indices), so the compiler eliminates the mask branch completely for interior iterations.

## KV-Cache Layout for Hybrid Models

During autoregressive decode, global layers and local layers require fundamentally different cache management:

- **Global layers** use standard paged KV blocks ([PagedAttention and KV-Cache Management](07-pagedattention-kv-cache.md)), appending a new physical block whenever `seq_len % block_size == 0`.
- **Local layers** allocate a fixed-capacity **ring buffer** of $W$ slots per sequence (or $\lceil W / P \rceil$ physical pages of size $P$ when unified under a single block allocator).

### Ring-Buffer Addressing and Paged Equivalence

When using a contiguous ring buffer of size $W$ for a local layer, writing token at logical position $p \ge 0$ maps to physical slot:

$$\text{slot}(p) = p \bmod W$$

When integrating local layers into a paged KV allocator with page size $P$ (assuming $P \mid W$, e.g., $P = 16, W = 4096 \implies 256$ pages), each sequence in a local layer holds a fixed `block_table` of $N_{\text{pages}} = W / P$ physical block IDs. Writing position $p$ maps to:

$$\text{logical\_page} = \left\lfloor \frac{p \bmod W}{P} \right\rfloor, \qquad \text{offset} = p \bmod P$$

This allows global and local layers to share the exact same physical GPU memory pool without external fragmentation.

### Post-RoPE Caching and Wrap-Around Correctness

Rotary Position Embeddings (RoPE) apply a position-dependent rotation $R_{\Theta, p}$ to queries and keys so that $q_t^\top k_p = (R_{\Theta, t} \tilde{q}_t)^\top (R_{\Theta, p} \tilde{k}_p) = \tilde{q}_t^\top R_{\Theta, p - t} \tilde{k}_p$.

- **Post-RoPE caching** (standard): $k_p = R_{\Theta, p} \tilde{k}_p$ is stored in the ring buffer at $\text{slot}(p) = p \bmod W$. Even though physical slots wrap around and are stored out of chronological order once $p \ge W$, each key vector already carries its true absolute rotation $R_{\Theta, p}$. During decode at step $t$, the query is rotated by $R_{\Theta, t}$ and attends to all $L_{\text{active}} = \min(t + 1, W)$ slots in any order—no ring-buffer linearization or copy is needed!
- **Pre-RoPE caching**: requires storing the logical position $p$ per slot and rotating keys on the fly during attention, adding compute and metadata reads.

> [!WARNING]
> When $t < W - 1$, slots $[t + 1, W - 1]$ in a pre-allocated ring buffer contain uninitialized memory. The decode kernel must bound the KV loop by `active_len = min(seq_len, W)` rather than reading all $W$ slots blindly.

### Decode Kernel for Ring-Buffered Local Layers

Because attention is permutation-invariant over the key-value set once RoPE is embedded, the decode kernel for a local layer simply iterates over `0 .. min(seq_len, W) - 1` linearly in memory—achieving coalesced reads across the ring buffer regardless of where the write head `seq_len % W` currently sits:

```python
@triton.jit
def _swa_decode_ring_fwd(
    Q, K_ring, V_ring, Out,
    SeqLens,
    stride_qb, stride_qh, stride_qd,
    stride_kb, stride_kh, stride_ks, stride_kd,
    stride_ob, stride_oh, stride_od,
    W: tl.constexpr,
    sm_scale,
    H_q: tl.constexpr,
    H_kv: tl.constexpr,
    BLOCK_N: tl.constexpr,
    HEAD_DIM: tl.constexpr,
):
    b = tl.program_id(0)
    h_q = tl.program_id(1)
    h_kv = h_q // (H_q // H_kv)

    seq_len = tl.load(SeqLens + b)
    active_len = tl.minimum(seq_len, W)

    offs_d = tl.arange(0, HEAD_DIM)
    q = tl.load(Q + b * stride_qb + h_q * stride_qh + offs_d * stride_qd)

    k_base = K_ring + b * stride_kb + h_kv * stride_kh
    v_base = V_ring + b * stride_vb + h_kv * stride_vh

    m_i = float("-inf")
    l_i = 0.0
    acc = tl.zeros([HEAD_DIM], dtype=tl.float32)

    for start_n in range(0, active_len, BLOCK_N):
        offs_n = start_n + tl.arange(0, BLOCK_N)
        mask_n = offs_n < active_len

        k = tl.load(k_base + offs_n[:, None] * stride_ks + offs_d[None, :] * stride_kd, mask=mask_n[:, None], other=0.0)
        v = tl.load(v_base + offs_n[:, None] * stride_ks + offs_d[None, :] * stride_kd, mask=mask_n[:, None], other=0.0)

        qk = tl.sum(q[None, :] * k, axis=1) * sm_scale
        qk = tl.where(mask_n, qk, float("-inf"))

        m_ij = tl.maximum(m_i, tl.max(qk, axis=0))
        p = tl.exp(qk - m_ij)
        alpha = tl.exp(m_i - m_ij)
        l_i = l_i * alpha + tl.sum(p, axis=0)
        acc = acc * alpha + tl.sum(p[:, None] * v, axis=0)
        m_i = m_ij

    out = acc / l_i
    tl.store(Out + b * stride_ob + h_q * stride_oh + offs_d * stride_od, out.to(Out.dtype.element_ty))
```

In a hybrid model, the layer scheduler dispatches global layers to a split-KV paged decode kernel (to parallelize across $N \gg W$ keys) and local layers to `_swa_decode_ring_fwd` (where $W \le 4096$ already fits comfortably in a single CTA or a small split count).
