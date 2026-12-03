---
title: 'Scheduling Causal Attention Tiles: Longest-Processing-Time First and the L2
  Swizzle'
---

# Scheduling Causal Attention Tiles: Longest-Processing-Time First and the L2 Swizzle

In causal self-attention, a query tile at row block $i \in \{0, 1, \dots, T-1\}$ attends only to key/value blocks $j \le i$. Unlike a dense GEMM where every output tile performs identical $K$-reduction work, causal attention forms a lower-triangular workload whose per-tile cost grows linearly from $1$ to $T$. Launching tiles in the natural ascending order $i = 0, 1, \dots, T-1$ leaves the GPU's Streaming Multiprocessors (SMs) severely imbalanced in the final wave—a classic **tail effect** that can waste 15%–25% of total execution time.

Reversing the launch order to **Longest-Processing-Time First (LPT)** eliminates the tail imbalance, yet naive LPT across multiple heads destroys L2 cache reuse on $K$ and $V$. Resolving both bottlenecks simultaneously requires a **swizzled LPT schedule** that front-loads heavy query tiles while keeping neighboring SMs grouped within the same key/value head.

## The Causal Tail Imbalance Problem

Let a sequence of length $N$ be partitioned into $T = \lceil N / B_r \rceil$ query tiles of height $B_r$, with key/value block size $B_c = B_r$. Tile $i$ processes $i + 1$ key/value blocks, giving it an execution cost proportional to $W_i = i + 1$. Across all $T$ tiles of a single head, the total work is:

$$W_{\text{total}} = \sum_{i=0}^{T-1} (i + 1) = \frac{T(T + 1)}{2}$$

On a GPU with $P$ SMs (for example, $P = 132$ on H100 or $P = 148$ on B200), the theoretical makespan lower bound is:

$$L^* = \max\!\left(\max_i W_i,\ \left\lceil \frac{W_{\text{total}}}{P} \right\rceil\right)$$

When the CUDA hardware work distributor dispatches thread blocks in ascending `blockIdx.x` order ($i = 0, 1, 2, \dots$), the cheapest tiles run first. By the time the longest tiles ($W_i \approx T$) are dispatched at the end, there are no short tiles left to backfill idle SMs. One SM finishes the final $W_{T-1} = T$ tile alone while $P - 1$ SMs sit idle.

### Concrete Makespan Comparison ($T = 12, P = 4$)

Consider scheduling $T = 12$ causal tiles with costs $\{1, 2, \dots, 12\}$ across $P = 4$ SMs using greedy list scheduling (each idle SM pulls the next tile in the queue):

- **Total work**: $\frac{12 \times 13}{2} = 78$ units.
- **Theoretical lower bound**: $L^* = \lceil 78 / 4 \rceil = 20$ units.

1. **Ascending Order ($1, 2, \dots, 12$)**:
   - $\text{SM}_0$: $1 + 5 + 9 = 15$
   - $\text{SM}_1$: $2 + 6 + 10 = 18$
   - $\text{SM}_2$: $3 + 7 + 11 = 21$
   - $\text{SM}_3$: $4 + 8 + 12 = 24$
   - **Makespan**: $t = 24$ ($20\%$ above the lower bound).

2. **Longest-Processing-Time First ($12, 11, \dots, 1$)**:
   - $\text{SM}_0$: $12 + 5 + 4 = 21$
   - $\text{SM}_1$: $11 + 6 + 3 = 20$
   - $\text{SM}_2$: $10 + 7 + 2 = 19$
   - $\text{SM}_3$: $9 + 8 + 1 = 18$
   - **Makespan**: $t = 21$ (only $5\%$ above the lower bound, with small tiles $1, 2, 3, 4$ cleanly filling the gaps).

![Two Gantt charts comparing 12 causal attention tiles with costs 1 through 12 scheduled across 4 SMs: ascending order finishes at t = 24, while longest-processing-time first finishes at t = 21 against the theoretical lower bound of 20.](../../images/diagram-lpt-gantt.svg)

Graham's classical theorem guarantees that LPT list scheduling on $P$ identical processors never exceeds $\left(\frac{4}{3} - \frac{1}{3P}\right) L^*$. For arithmetic causal costs $1, 2, \dots, T$, LPT is even tighter: whenever $T \ge 2P$, the small tiles at the tail of the queue equalize all SMs within a single short-tile remainder.

## Multi-Head Scheduling and the L2 Swizzle Conflict

In real attention layers, we launch $B \times H_q \times T$ tiles across $B$ batches and $H_q$ query heads. Under Grouped Query Attention (GQA) with $g = H_q / H_{\text{kv}}$ query heads sharing each KV head, every query tile belonging to the same `(batch, kv_head)` reads the exact same $K$ and $V$ tensors from HBM.

This creates a direct tension between **load balance** and **L2 cache locality**:

- **Head-Major Ascending (`for b, h_kv, h_g, q`)**: All SMs in a wave work on the same `(b, h_kv)`, maximizing L2 hit rate on $K, V$. However, if $T$ is large relative to $P$, the last head hits the full causal tail imbalance.
- **Pure Global LPT (`for q descending, then b, h`)**: Every SM in the first wave executes $q = T - 1$ for a *different* `(b, h_kv)`. Because $P = 132$ SMs simultaneously stream $K, V$ for 132 distinct `(b, h_kv)` pairs, their combined working set ($132 \times 2 N D \cdot 2\text{ bytes}$) blows past the 50–128 MB L2 cache, collapsing $K, V$ reuse to zero.

> [!WARNING]
> Pure LPT across interleaved heads can make a causal attention kernel *slower* than ascending order when $K, V$ bandwidth is the bottleneck, because L2 cache thrashing forces repeated HBM reads of $K$ and $V$.

## Swizzled LPT: Balancing Waves Without Thrashing L2

To capture both LPT load balance and L2 cache locality, group $G$ consecutive query tiles—or all $g$ GQA query heads sharing a `kv_head`—into an **L2 swizzle group** while iterating query blocks in descending order:

1. **Grouped Swizzle Along `q_tile` (Descending)**: Partition the $T$ query tiles into groups of size $G$ (e.g., $G = 4$ or $G = 8$). Within a wave, assign $G$ adjacent SMs to `(b, h_kv, q_group)` so they share the same $K, V$ prefix in L2.
2. **GQA Head Co-location**: Keep all $g = H_q / H_{\text{kv}}$ query heads for the same `(b, h_kv, q_tile)` adjacent in the schedule. Because all $g$ heads read identical $K, V$ tiles at identical sequence positions, co-locating them yields an immediate $g\times$ L2 amplification at zero extra load-imbalance cost.
3. **Persistent Work-Stealing Queue**: On Hopper and Blackwell, launching a persistent grid of `grid = (num_sms,)` with a single global atomic work counter `atomicAdd(tile_counter, 1)` (or static round-robin over swizzled tile IDs) lets faster SMs dynamically pull remaining short tiles without waiting for wave barriers.

### Triton Swizzled-LPT Tile Index Mapper

The helper below maps a linear `pid` (or persistent work-item index `work_id`) to `(batch_idx, head_q_idx, q_tile_idx)` using descending `q_tile` groups of size `GROUP_M` co-located by `head_kv`:

```python
import triton
import triton.language as tl


@triton.jit
def swizzled_lpt_tile_id(
    work_id,
    num_q_tiles,
    H_q: tl.constexpr,
    H_kv: tl.constexpr,
    GROUP_M: tl.constexpr,
):
    """Map linear work_id to (batch, head_q, q_tile) with LPT + L2 swizzle."""
    GQA_RATIO: tl.constexpr = H_q // H_kv
    tiles_per_kv_group = num_q_tiles * GQA_RATIO

    # Outer decomposition: (batch, head_kv)
    kv_linear = work_id // tiles_per_kv_group
    local_id = work_id % tiles_per_kv_group

    batch_idx = kv_linear // H_kv
    head_kv = kv_linear % H_kv

    # Within a (batch, head_kv) slice, group GROUP_M descending q_tiles across GQA heads
    group_width = GROUP_M * GQA_RATIO
    group_id = local_id // group_width
    in_group = local_id % group_width

    # Number of q_tiles actually present in this group (handles tail group)
    q_group_start = group_id * GROUP_M
    valid_m = tl.minimum(GROUP_M, num_q_tiles - q_group_start)

    local_m = in_group % valid_m
    gqa_offset = in_group // valid_m

    # Reverse q_tile order so longest tiles (num_q_tiles - 1) launch first!
    q_tile_asc = q_group_start + local_m
    q_tile_desc = (num_q_tiles - 1) - q_tile_asc
    head_q = head_kv * GQA_RATIO + gqa_offset

    return batch_idx, head_q, q_tile_desc
```

Notice the ordering when `num_q_tiles = 64`, `GROUP_M = 8`, and `GQA_RATIO = 4` (32 tiles per swizzle group):
- `work_id = 0..31` launches `q_tile = 63..56` across all 4 query heads sharing `head_kv = 0`.
- All 32 CTAs hit the exact same `K, V` prefix `[0 .. 63]` of `head_kv = 0` simultaneously in L2.
- Every `GROUP_M` block steps downward (`63..56`, then `55..48`, ..., down to `7..0`), guaranteeing that the heaviest tiles run first and the lightest tiles (`q_tile = 0..7`) close out the tail.

## Quantifying the Speedup

On a B200 ($P = 148$ SMs) running causal attention with $B = 2, H_q = 32, H_{\text{kv}} = 8, N = 16{,}384, B_r = 128$ ($T = 128$ query tiles):
- Total tiles $= 2 \times 32 \times 128 = 8{,}192$ tiles across $\approx 55.4$ waves.
- **Ascending order** leaves the final wave dominated by `q_tile = 127` ($128$ $K/V$ steps) alongside shorter tiles, adding ~12%–18% tail overhead.
- **Swizzled LPT** (`GROUP_M = 8`, GQA-grouped) front-loads `q_tile = 127..120` into the early waves, shrinks the final wave's maximum tile cost to `q_tile <= 7` ($8$ $K/V$ steps), and preserves $> 90\%$ L2 hit rate on $K, V$ within each GQA group.

For persistent kernels on Hopper and Blackwell, combine `swizzled_lpt_tile_id` with a `while` loop over `work_id += num_sms` (or an atomic global counter) so SMs that finish short tail tiles immediately steal work from the next `(batch, head_kv)` group.
