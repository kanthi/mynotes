---
title: Jagged Flash Attention on Blackwell with TLX
---

# Jagged Flash Attention on Blackwell with TLX

Production LLM, vision-language, and recommender workloads rarely process uniform-length batches. Padding a batch of sequences with lengths $[128, 8192, 512, 256]$ to a dense `[4, 8192, H, D]` tensor wastes $72\%$ of compute and HBM capacity on zeroed tokens. Instead, inference and training engines pack variable-length sequences into a **jagged** (varlen) tensor of shape `[total_tokens, H, D]` indexed by a cumulative offset array `cu_seqlens` of shape `[B + 1]`.

Implementing jagged FlashAttention on Blackwell requires reconciling irregular sequence boundaries with hardware primitives—TMA, TMEM, and `tcgen05.mma`—that are designed for uniform, statically strided tiles. **TLX (Triton Language Extensions)** exposes these Blackwell hardware primitives directly inside Python, allowing warp-specialized producer/MMA/consumer pipelines without dropping to raw C++ CUTLASS templates.

## The Jagged Packing Layout and Boundary Hazard

Given $B$ sequences with lengths $L_0, L_1, \dots, L_{B-1}$ and total token count $T = \sum_{b=0}^{B-1} L_b$, the packed tensors have shape:
- `Q`: `[T, H_q, D]`
- `K, V`: `[T, H_kv, D]`
- `cu_seqlens`: `[B + 1]` in `int32`, where sequence $b$ occupies rows $[\text{cu\_seqlens}[b],\ \text{cu\_seqlens}[b+1])$.

Two hazards arise when moving from fixed-length attention to jagged attention on Blackwell:

1. **Cross-Sequence Contamination via TMA**: A TMA 2D descriptor configured on the packed `[T, H_kv, D]` buffer only clamps out-of-bounds reads against the global row count $T$, not against $\text{cu\_seqlens}[b+1]$. When sequence $b$'s final $K/V$ tile is shorter than $B_c$, TMA happily loads tokens belonging to sequence $b+1$ into shared memory. If those tokens are not masked to $-\infty$ in $S_{ij}$ before `exp2` and $PV$, sequence $b$ attends to sequence $b+1$'s tokens.
2. **Dynamic Tile-to-Sequence Mapping**: Because sequence lengths vary, `program_id(0)` cannot simply compute `b = pid // num_tiles`. Launching a 2D grid `(max_num_q_tiles, B * H_q)` wastes thread blocks on short sequences; flattening all active query tiles into a 1D work queue or precomputing a compact tile-mapping table eliminates empty CTAs.

## Precomputing the Jagged Tile Map

Rather than performing a binary search over `cu_seqlens` inside every CTA, a lightweight host or launcher kernel builds a flat tile descriptor array of length $N_{\text{tiles}} = \sum_{b=0}^{B-1} \lceil L_b / B_r \rceil$:

```python
import torch


def build_jagged_tile_map(cu_seqlens: torch.Tensor, block_m: int) -> tuple[torch.Tensor, torch.Tensor]:
    """Map each linear Q-tile index to (batch_idx, local_q_tile_idx)."""
    seqlens = cu_seqlens[1:] - cu_seqlens[:-1]
    tiles_per_seq = (seqlens + block_m - 1) // block_m
    total_tiles = int(tiles_per_seq.sum().item())

    batch_ids = torch.repeat_interleave(
        torch.arange(seqlens.numel(), device=cu_seqlens.device, dtype=torch.int32),
        tiles_per_seq,
    )
    # Compute local tile index within each sequence
    tile_starts = torch.cumsum(tiles_per_seq, dim=0) - tiles_per_seq
    local_tile_ids = torch.arange(total_tiles, device=cu_seqlens.device, dtype=torch.int32) - torch.repeat_interleave(
        tile_starts, tiles_per_seq
    )
    return batch_ids, local_tile_ids
```

For $B = 64$ sequences, $N_{\text{tiles}}$ is typically a few thousand integers—a negligible overhead compared to the attention kernel itself—and gives every CTA $O(1)$ lookup of its exact sequence bounds `q_start = cu_seqlens[b] + local_tile * BLOCK_M` and `seqlen = cu_seqlens[b + 1] - cu_seqlens[b]`.

## TLX Primitives for Blackwell Warp Specialization

Standard Triton abstracts away warps, shared memory allocation, and hardware barriers. **TLX** extends Triton with explicit control over Blackwell's asynchronous execution model while keeping Python ergonomics:

- **`tlx.alloc_tensors` / `tlx.tmem_alloc`**: Explicitly allocates multi-buffered SMEM staging tiles for $Q, K, V$ and TMEM accumulator buffers for $S = QK^T$ and $O = PV$.
- **`tlx.mbarrier`**: Declares hardware asynchronous barriers for producer-consumer synchronization between TMA, `tcgen05.mma`, and softmax warps.
- **`tlx.async_load` / `tlx.async_store`**: Lowers directly to TMA bulk tensor transfers, tracking completion on an `mbarrier`.
- **`tlx.async_dot`**: Emits `tcgen05.mma` targeting TMEM accumulators without blocking the issuing warp.
- **`tlx.warp_specialize`**: Partitions the CTA's warps into explicit roles (TMA producer, MMA issuer, softmax/output consumers) with independent register budgets via `num_regs`.

> [!NOTE]
> Because `tlx.warp_specialize` assigns separate register counts per role—for example, 40 registers for the TMA/MMA producer warps and 192 registers for the softmax consumer warps—the consumer warps get maximum register headroom for online softmax and FMA `exp2` without wasting registers on warps that only issue TMA or `tcgen05.mma`.

## Jagged FlashAttention Kernel in TLX

The following TLX kernel implements causal jagged FlashAttention with Grouped Query Attention (GQA), combining $O(1)$ jagged tile lookup, circular multi-stage TMA buffering, `tcgen05.mma` into TMEM, and strict boundary masking on both $K$ (preventing sequence bleed) and $Q$ (preventing out-of-bounds stores).

```python
import triton
import triton.language as tl
import triton.language.extra.tlx as tlx


@triton.jit
def jagged_fa_tlx_kernel(
    Q_ptr,
    K_ptr,
    V_ptr,
    O_ptr,
    cu_seqlens_ptr,
    tile_batch_ptr,
    tile_local_ptr,
    stride_qt,
    stride_qh,
    stride_kt,
    stride_kh,
    stride_ot,
    stride_oh,
    sm_scale,
    H_q: tl.constexpr,
    H_kv: tl.constexpr,
    HEAD_DIM: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_N: tl.constexpr,
    NUM_STAGES: tl.constexpr,
):
    tile_idx = tl.program_id(0)
    head_q = tl.program_id(1)
    head_kv = head_q // (H_q // H_kv)

    # 1. O(1) Jagged sequence metadata lookup
    batch_idx = tl.load(tile_batch_ptr + tile_idx)
    local_m_idx = tl.load(tile_local_ptr + tile_idx)
    seq_start = tl.load(cu_seqlens_ptr + batch_idx)
    seq_end = tl.load(cu_seqlens_ptr + batch_idx + 1)
    seqlen = seq_end - seq_start

    q_row_start = local_m_idx * BLOCK_M
    if q_row_start >= seqlen:
        return

    # Causal upper bound for K/V iterations in this query tile
    max_kv_end = tl.minimum(seqlen, q_row_start + BLOCK_M)
    num_kv_steps = tl.cdiv(max_kv_end, BLOCK_N)

    # 2. Allocate SMEM ring buffers and TMEM accumulators
    q_smem = tlx.alloc_tensors([BLOCK_M, HEAD_DIM], dtype=tl.bfloat16, num_buffers=1)
    k_smem = tlx.alloc_tensors([BLOCK_N, HEAD_DIM], dtype=tl.bfloat16, num_buffers=NUM_STAGES)
    v_smem = tlx.alloc_tensors([BLOCK_N, HEAD_DIM], dtype=tl.bfloat16, num_buffers=NUM_STAGES)

    s_tmem = tlx.tmem_alloc([BLOCK_M, BLOCK_N], dtype=tl.float32, num_buffers=2)
    o_tmem = tlx.tmem_alloc([BLOCK_M, HEAD_DIM], dtype=tl.float32, num_buffers=1)

    kv_full_bar = tlx.alloc_mbarriers(NUM_STAGES)
    kv_empty_bar = tlx.alloc_mbarriers(NUM_STAGES)
    s_ready_bar = tlx.alloc_mbarriers(2)
    s_done_bar = tlx.alloc_mbarriers(2)

    # Base pointers shifted to the current head
    q_base = Q_ptr + head_q * stride_qh
    k_base = K_ptr + head_kv * stride_kh
    v_base = V_ptr + head_kv * stride_kh
    o_base = O_ptr + head_q * stride_oh

    with tlx.warp_specialize():
        # --- Role 0: TMA Producer Warp ---
        with tlx.role(role_id=0, num_warps=1, num_regs=40):
            # Load Q tile once into SMEM
            tlx.async_load(
                q_smem[0],
                q_base + (seq_start + q_row_start) * stride_qt,
                shape=[BLOCK_M, HEAD_DIM],
                stride=[stride_qt, 1],
            )
            for step in range(num_kv_steps):
                stage = step % NUM_STAGES
                phase = (step // NUM_STAGES) & 1
                tlx.mbarrier_wait(kv_empty_bar[stage], phase ^ 1)

                kv_offset = seq_start + step * BLOCK_N
                tlx.async_load(
                    k_smem[stage],
                    k_base + kv_offset * stride_kt,
                    shape=[BLOCK_N, HEAD_DIM],
                    stride=[stride_kt, 1],
                    barrier=kv_full_bar[stage],
                )
                tlx.async_load(
                    v_smem[stage],
                    v_base + kv_offset * stride_kt,
                    shape=[BLOCK_N, HEAD_DIM],
                    stride=[stride_kt, 1],
                    barrier=kv_full_bar[stage],
                )

        # --- Role 1: tcgen05.mma Issuer Warp ---
        with tlx.role(role_id=1, num_warps=1, num_regs=40):
            for step in range(num_kv_steps):
                stage = step % NUM_STAGES
                s_buf = step & 1
                phase = (step // NUM_STAGES) & 1
                tlx.mbarrier_wait(kv_full_bar[stage], phase)
                tlx.mbarrier_wait(s_done_bar[s_buf], (step // 2) & 1 ^ 1)

                # S = Q @ K^T -> TMEM
                tlx.async_dot(
                    q_smem[0],
                    tl.trans(k_smem[stage]),
                    acc=s_tmem[s_buf],
                    init_acc=True,
                    barrier=s_ready_bar[s_buf],
                )

        # --- Role 2: Softmax & Output Consumer Warps ---
        with tlx.role(role_id=2, num_warps=4, num_regs=192):
            m_i = tl.full([BLOCK_M], float("-inf"), dtype=tl.float32)
            l_i = tl.zeros([BLOCK_M], dtype=tl.float32)
            o_acc = tl.zeros([BLOCK_M, HEAD_DIM], dtype=tl.float32)

            offs_m = q_row_start + tl.arange(0, BLOCK_M)
            log2_e: tl.constexpr = 1.4426950408889634
            qk_scale = sm_scale * log2_e

            for step in range(num_kv_steps):
                stage = step % NUM_STAGES
                s_buf = step & 1
                tlx.mbarrier_wait(s_ready_bar[s_buf], (step // 2) & 1)

                s_tile = tlx.tmem_load(s_tmem[s_buf])
                offs_n = step * BLOCK_N + tl.arange(0, BLOCK_N)

                # Guard BOTH causal diagonal AND jagged seqlen boundary
                valid_mask = (offs_m[:, None] >= offs_n[None, :]) & (offs_n[None, :] < seqlen)
                s_tile = tl.where(valid_mask, s_tile * qk_scale, float("-inf"))

                m_new = tl.maximum(m_i, tl.max(s_tile, axis=1))
                alpha = tl.exp2(m_i - m_new)
                p = tl.exp2(s_tile - m_new[:, None])

                l_i = l_i * alpha + tl.sum(p, axis=1)
                o_acc = o_acc * alpha[:, None]

                v_tile = tlx.smem_load(v_smem[stage])
                o_acc += tl.dot(p.to(tl.bfloat16), v_tile)
                m_i = m_new

                tlx.mbarrier_arrive(s_done_bar[s_buf])
                tlx.mbarrier_arrive(kv_empty_bar[stage])

            # Normalize and store valid rows within [seq_start, seq_end)
            o_out = (o_acc / l_i[:, None]).to(tl.bfloat16)
            offs_d = tl.arange(0, HEAD_DIM)
            out_ptrs = o_base + (seq_start + offs_m[:, None]) * stride_ot + offs_d[None, :]
            tl.store(out_ptrs, o_out, mask=(offs_m[:, None] < seqlen))
```

## Performance Analysis on Blackwell

Combining jagged tile mapping with TLX warp specialization eliminates two distinct sources of inefficiency:
1. **Zero Padding Compute**: For real-world chat/coding workloads where sequence lengths follow a power-law distribution (mean 1,024, max 16,384), packed jagged attention executes $16\times$ fewer MMA tiles than padded dense attention.
2. **Boundary Masking Without Control-Flow Divergence**: Because `valid_mask = (offs_m[:, None] >= offs_n[None, :]) & (offs_n[None, :] < seqlen)` is evaluated only on the tail/diagonal tiles (`step >= q_row_start // BLOCK_N`), interior tiles can skip masking altogether in a split loop (`0 .. q_row_start // BLOCK_N`), preserving full Tensor Core and FMA `exp2` throughput on long sequences.
