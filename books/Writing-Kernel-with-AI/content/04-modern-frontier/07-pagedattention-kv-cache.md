---
title: PagedAttention and the KV Cache
---

# PagedAttention and the KV Cache

Autoregressive LLM decoding caches the Key ($K$) and Value ($V$) tensors of every past token so each new token avoids recomputing the full prefix. In naive serving engines, each request pre-allocates a contiguous `[max_seq_len, H_kv, D]` buffer in GPU HBM. Because actual output lengths are unknown at request arrival and vary wildly across a batch, contiguous pre-allocation wastes 60%–94% of GPU memory on internal fragmentation (reserved unused slots), external fragmentation (unusable gaps between variable-sized allocations), and duplicated prefix states (shared system prompts).

**PagedAttention** applies operating-system virtual memory paging to the KV cache. Instead of storing a sequence's KV cache in one contiguous slab, it partitions each sequence into fixed-size **logical blocks** of $B_{\text{blk}}$ tokens and maps them via a per-sequence **block table** to non-contiguous **physical blocks** in a global memory pool.

## Memory Fragmentation and Virtual-to-Physical Paging

Consider a 70B Llama-class model using Grouped Query Attention ($H_{\text{kv}} = 8, D = 128$) across $L = 80$ layers in FP16/BF16:
- **Per-token KV footprint**: $2 \text{ (K+V)} \times 8 \times 128 \times 2\text{ B} \times 80 = 327{,}680\text{ B} \approx 320\text{ KB/token}$.
- **Contiguous pre-allocation** for `max_seq_len = 32,768` reserves $10.5\text{ GB}$ per request. On an $80\text{ GB}$ H100 with $\sim 35\text{ GB}$ available for KV cache after weights, the server is capped at batch size $3$—even if average sequence length is only $2{,}048$ tokens ($6.25\%$ utilization, $93.75\%$ wasted VRAM).

PagedAttention eliminates this waste by allocating physical blocks on demand:
- **Block Size ($B_{\text{blk}}$)**: Typically $16$, $32$, or $64$ tokens. A sequence of length $S$ consumes $\lceil S / B_{\text{blk}} \rceil$ physical blocks, bounding internal fragmentation strictly to at most $B_{\text{blk}} - 1$ tokens per sequence (under $1\%$ for $S = 2{,}048, B_{\text{blk}} = 16$).
- **Block Table**: An `int32` tensor `block_table[batch_idx, logical_blk_idx] -> physical_blk_id`.
- **Copy-on-Write (CoW) & Prefix Caching**: Multiple requests sharing a common system prompt or beam-search prefix point their leading logical blocks to the *same* physical block IDs with `ref_count > 1`. Only when a sequence diverges and writes into a shared partially filled tail block does the runtime copy that single block (`ref_count` decremented, new block allocated).

## Physical KV Cache Layouts for Coalesced Loads

During the decode phase (1 query token per sequence), attention is strictly memory-bandwidth bound. For a single sequence with $H_q$ query heads and $H_{\text{kv}}$ KV heads, reading $S$ cached $K, V$ tokens in FP16 performs $4 H_q S D$ FLOPs while reading $4 H_{\text{kv}} S D$ bytes:

$$\text{Arithmetic Intensity} = \frac{4 H_q S D}{4 H_{\text{kv}} S D} = \frac{H_q}{H_{\text{kv}}}\text{ FLOP/byte}$$

Even with an $8:1$ GQA ratio ($8\text{ FLOP/byte}$), decode sits $35\times$ below an H100's $\sim 295\text{ FLOP/byte}$ ridge point (see [The Roofline Model and Hardware Limits](../01-parallelism-cpu-to-gpu/02-roofline-model-and-limits.md)). Every wasted HBM transaction directly reduces token throughput.

To achieve full 128-byte coalesced memory transactions (`LDG.E.128`), production kernels (such as vLLM's PagedAttention) use a vectorized 5D layout for `K` and `V`:

- **Key Cache**: `[num_blocks, H_kv, D // x, B_blk, x]`, where $x = 16 / \text{sizeof(dtype)}$ ($x = 8$ for FP16/BF16, $x = 16$ for FP8). Placing `x` innermost along `D` lets a single thread load 16 consecutive bytes (8 BF16 elements) in one `LDG.E.128` instruction, while adjacent threads in a warp load adjacent tokens across `B_blk`, coalescing into a single 128-byte cache line.
- **Value Cache**: `[num_blocks, H_kv, D, B_blk]` (or `[num_blocks, H_kv, B_blk, D]`). Because $V$ is multiplied by attention weights $p_j$ along the token dimension $B_{\text{blk}}$ and accumulated along $D$, keeping `D` contiguous when loading full `[B_blk, D]` tiles in Triton gives coalesced vector loads for both `K` and `V`.

> [!TIP]
> In Triton, a clean `[num_blocks, H_kv, B_blk, D]` layout (or `[num_blocks, B_blk, H_kv, D]` for flash-decoding) lets `tl.load` issue vectorized 128-bit loads across `D` without manual `x`-packing, because Triton tiles the entire `[BLOCK_N, HEAD_DIM]` block at once rather than assigning one thread per dot-product lane.

## Triton PagedAttention Decode Kernel

The kernel below implements GQA PagedAttention for single-token decoding (`q_len = 1`) over a `[num_blocks, H_kv, B_blk, HEAD_DIM]` KV cache. Each program `(seq_idx, head_kv)` loads all `GQA_RATIO` query heads sharing `head_kv` together—turning the vector-matrix dot product into a small `GQA_RATIO x HEAD_DIM` tile reuse of `K` and `V`—iterates over `block_table[seq_idx, :]`, and computes online softmax.

```python
import triton
import triton.language as tl


@triton.jit
def paged_attention_decode_kernel(
    Q_ptr,            # [B, H_q, HEAD_DIM]
    K_cache_ptr,      # [num_blocks, H_kv, BLOCK_SIZE, HEAD_DIM]
    V_cache_ptr,      # [num_blocks, H_kv, BLOCK_SIZE, HEAD_DIM]
    Out_ptr,          # [B, H_q, HEAD_DIM]
    block_table_ptr,  # [B, max_num_blocks] int32
    context_lens_ptr, # [B] int32
    stride_qb,
    stride_qh,
    stride_k_blk,
    stride_k_h,
    stride_k_tok,
    stride_ob,
    stride_oh,
    stride_bt_b,
    sm_scale,
    H_q: tl.constexpr,
    H_kv: tl.constexpr,
    HEAD_DIM: tl.constexpr,
    BLOCK_SIZE: tl.constexpr,
    GQA_GROUP: tl.constexpr,
):
    seq_idx = tl.program_id(0)
    head_kv = tl.program_id(1)

    seq_len = tl.load(context_lens_ptr + seq_idx)
    num_blocks = tl.cdiv(seq_len, BLOCK_SIZE)

    # Load all GQA query heads sharing head_kv: [GQA_GROUP, HEAD_DIM]
    offs_g = tl.arange(0, GQA_GROUP)
    offs_d = tl.arange(0, HEAD_DIM)
    head_q_ids = head_kv * GQA_GROUP + offs_g
    q_ptrs = Q_ptr + seq_idx * stride_qb + head_q_ids[:, None] * stride_qh + offs_d[None, :]
    q = tl.load(q_ptrs, mask=(head_q_ids[:, None] < H_q), other=0.0).to(tl.float32)

    log2_e: tl.constexpr = 1.4426950408889634
    qk_scale = sm_scale * log2_e

    m_i = tl.full([GQA_GROUP], float("-inf"), dtype=tl.float32)
    l_i = tl.zeros([GQA_GROUP], dtype=tl.float32)
    acc = tl.zeros([GQA_GROUP, HEAD_DIM], dtype=tl.float32)

    offs_tok = tl.arange(0, BLOCK_SIZE)

    for logical_blk in range(num_blocks):
        # Indirection: logical block -> physical block in global pool
        phys_blk = tl.load(block_table_ptr + seq_idx * stride_bt_b + logical_blk)
        kv_base = phys_blk * stride_k_blk + head_kv * stride_k_h

        k_ptrs = K_cache_ptr + kv_base + offs_tok[:, None] * stride_k_tok + offs_d[None, :]
        v_ptrs = V_cache_ptr + kv_base + offs_tok[:, None] * stride_k_tok + offs_d[None, :]

        token_ids = logical_blk * BLOCK_SIZE + offs_tok
        tok_mask = token_ids < seq_len

        k = tl.load(k_ptrs, mask=tok_mask[:, None], other=0.0).to(tl.float32)
        v = tl.load(v_ptrs, mask=tok_mask[:, None], other=0.0).to(tl.float32)

        # Attention scores: [GQA_GROUP, BLOCK_SIZE]
        # Uses matrix-style outer reduction; for GQA_GROUP >= 16, tl.dot can be used
        qk = tl.sum(q[:, None, :] * k[None, :, :], axis=2) * qk_scale
        qk = tl.where(tok_mask[None, :], qk, float("-inf"))

        # Online softmax update
        m_new = tl.maximum(m_i, tl.max(qk, axis=1))
        alpha = tl.exp2(m_i - m_new)
        p = tl.exp2(qk - m_new[:, None])

        l_i = l_i * alpha + tl.sum(p, axis=1)
        acc = acc * alpha[:, None] + tl.sum(p[:, :, None] * v[None, :, :], axis=1)
        m_i = m_new

    out = (acc / l_i[:, None]).to(tl.bfloat16)
    o_ptrs = Out_ptr + seq_idx * stride_ob + head_q_ids[:, None] * stride_oh + offs_d[None, :]
    tl.store(o_ptrs, out, mask=(head_q_ids[:, None] < H_q))
```

## Scaling Limits and Split-KV

The single-CTA-per-`(seq, head_kv)` schedule above saturates the GPU only when `batch_size * H_kv` is at least $2\times$–$4\times$ the SM count (e.g., $B \ge 64$ with $H_{\text{kv}} = 8$ on an H100 with 132 SMs). When decoding a small batch at long context—such as $B = 2, S = 65{,}536$—only $16$ CTAs launch, leaving $88\%$ of SMs idle!

To overcome low-batch under-occupancy, production serving stacks partition each sequence's `num_blocks` across $P_{\text{split}}$ parallel CTAs and merge their partial `(acc, m_i, l_i)` states in a lightweight reduction kernel, as covered in [Flash Decoding and Split-KV](08-flash-decoding-split-kv.md). Furthermore, compressing the paged physical blocks themselves to 4-bit or 8-bit formats (see [TurboQuant KV Cache Quantization](08b-turboquant-kv-cache-quantization.md)) cuts HBM traffic per token by $2\times$–$4\times$ while keeping the exact same `block_table` paging machinery.
