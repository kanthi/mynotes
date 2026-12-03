---
title: 'Split-K and Stream-K: The Last Wave of a GEMM'
---

# Split-K and Stream-K: The Last Wave of a GEMM

A Tensor Core kernel that achieves $95\%$ peak throughput on a single tile can still lose $30\%$–$50\%$ of full-GPU performance when the output grid does not divide evenly across the GPU's Streaming Multiprocessors (SMs). This utilization cliff is **wave quantization**.

## Wave Quantization and the Tail Effect

Suppose a GEMM launches $N_{\text{tiles}} = \lceil M / B_M \rceil \times \lceil N / B_N \rceil$ thread-block tiles onto a GPU with $N_{\text{SM}}$ SMs (for example, $132$ SMs on an H100 SXM5 or $108$ SMs on an A100). When large Tensor Core tiles ($128 \times 128$ or $128 \times 256$) consume enough SMEM and registers to limit residency to $1$ CTA per SM, the GPU executes the grid in $\lceil N_{\text{tiles}} / N_{\text{SM}} \rceil$ sequential **waves**. The wave efficiency is:

$$\eta_{\text{wave}} = \frac{N_{\text{tiles}}}{N_{\text{SM}} \cdot \lceil N_{\text{tiles}} / N_{\text{SM}} \rceil}$$

Consider an H100 ($N_{\text{SM}} = 132$) running $B_M = 128, B_N = 256$:
- At $M = 2048, N = 2048$: $N_{\text{tiles}} = 16 \times 8 = 128$ tiles $\implies 1$ wave, $\eta_{\text{wave}} = \frac{128}{132} = 97.0\%$.
- At $M = 2048, N = 2304$: $N_{\text{tiles}} = 16 \times 9 = 144$ tiles $\implies 2$ waves. Wave 1 occupies all $132$ SMs, and Wave 2 runs just $12$ tiles while **$120$ SMs sit idle**:
  $$\eta_{\text{wave}} = \frac{144}{2 \times 132} = 54.5\%$$

Adding $12.5\%$ more work ($128 \to 144$ tiles) nearly **doubles** the execution time.

## Split-K: Parallelizing Along $K$

When $M$ and $N$ are small relative to $K$—common in LLM decode projections such as $M = 64, N = 4096, K = 14336$, which yields only $1 \times 16 = 16$ tiles of $128 \times 256$—data-parallel tiling leaves $116$ of $132$ H100 SMs completely unused.

**Split-K** partitions the reduction dimension $K$ into $S$ slices of size $\lceil K / S \rceil$, launching $S \times N_{\text{tiles}}$ CTAs. Each CTA computes a partial $B_M \times B_N$ sum over its $K$-slice, followed by a cross-slice reduction:

1. **Two-pass workspace reduction**: Each CTA writes its partial FP32 tile to a global buffer of size $S \times M \times N \times 4$ bytes, and a second lightweight kernel reduces the $S$ slices into $C$ and runs the epilogue (bias, activation, type cast).
2. **Atomic reduction (`atomicAdd`)**: CTAs accumulate directly into an FP32 output buffer. This eliminates the workspace and second kernel, but introduces hardware contention and non-deterministic floating-point rounding order.

### Why Split-K Cannot Fix Arbitrary Tail Waves

Split-K scales the grid by an integer factor $S \in \{2, 3, 4, \dots\}$. For $144$ tiles on $132$ SMs:
- $S = 2$ produces $288$ tiles ($3$ waves, $\eta_{\text{wave}} = 72.7\%$).
- Reaching $\eta_{\text{wave}} = 100\%$ requires $S = 11$ ($1584 = 12 \times 132$ tiles), which multiplies global reduction traffic and workspace memory by $11\times$ and shrinks each $K$-slice to the point where Tensor Core pipeline startup dominates.

## Stream-K: Work-Centric Persistent Scheduling

**Stream-K** eliminates integer quantization by scheduling work at the granularity of individual $K$-loop iterations ($B_K$-tiles) across a **persistent grid** of $P$ CTAs (typically $P = N_{\text{SM}}$, or $2 \cdot N_{\text{SM}}$ if occupancy allows $2$ CTAs/SM).

![Stream-K versus data-parallel scheduling on a toy GPU with 4 SMs and 5 tiles; Split-K, the CUTLASS heuristic and the two reduction modes](../../images/diagram-stream-k-gemm.svg)

Let $K_{\text{iters}} = \lceil K / B_K \rceil$ be the number of $K$-steps per output tile. Total work is:

$$W_{\text{total}} = N_{\text{tiles}} \times K_{\text{iters}}$$

Stream-K flattens all `(tile_idx, k_iter)` pairs into a 1D range $[0, W_{\text{total}})$ and assigns each persistent CTA $p \in [0, P)$ a contiguous interval of $\approx W_{\text{total}} / P$ iterations:

```cpp
// Work-centric iteration range for persistent CTA p in [0, P)
int64_t total_iters = int64_t(num_tiles) * k_iters;
int64_t iter_begin  = (total_iters * p) / P;
int64_t iter_end    = (total_iters * (p + 1)) / P;

while (iter_begin < iter_end) {
    int tile_idx   = iter_begin / k_iters;
    int k_start    = iter_begin % k_iters;
    int tile_end   = (tile_idx + 1) * k_iters;
    int k_stop     = min(iter_end, int64_t(tile_end)) - tile_idx * k_iters;

    // Accumulate tile_idx over [k_start, k_stop)
    accumulate_k_slice(tile_idx, k_start, k_stop, accum);

    if (k_start == 0 && k_stop == k_iters) {
        // Full tile owned by this CTA: write C directly, zero overhead
        store_epilogue(tile_idx, accum);
    } else {
        // Partial tile: participate in cross-CTA reduction
        reduce_partial_tile(tile_idx, k_start, k_stop, accum);
    }
    iter_begin += (k_stop - k_start);
}
```

In the 4-SM, 5-tile example ($K_{\text{iters}} = 4 \implies W_{\text{total}} = 20$):
- **Data-parallel** takes $8$ iteration-times ($\eta_{\text{wave}} = 62.5\%$) because Wave 2 runs Tile 4 on SM 0 alone.
- **Stream-K** assigns $20 / 4 = 5$ iterations to every SM. SM 0 computes Tile 0 ($4$ iters) plus $1$ iter of Tile 4; SM 1 computes Tile 1 plus $1$ iter of Tile 4; SMs 2 and 3 do the same. All 4 SMs finish together in $5$ iteration-times ($\eta_{\text{wave}} = 100\%$).

## The CUTLASS Hybrid Heuristic and Reduction Modes

Splitting *every* tile across SMs when $N_{\text{tiles}} \gg P$ would create unnecessary partial-sum reductions. Production CUTLASS Stream-K kernels use a **two-phase hybrid schedule**:

Let $N_{\text{tiles}} = q \cdot P + r$ where $0 \le r < P$:
1. If $q \ge 1$ and $r > 0$, run the first $(q - 1) \cdot P$ tiles in **pure data-parallel mode** (each CTA owns complete tiles, zero partial-sum buffers, zero synchronization).
2. Run the remaining $P + r$ tiles (one full wave plus the remainder $r$, or just $r$ if $q = 0$) in **Stream-K mode** across all $P$ SMs.

Covering $P + r$ tiles across $P$ SMs ensures that each Stream-K CTA does substantial work and bounds the number of split tiles—and therefore the workspace size—to $O(P \cdot B_M \cdot B_N)$ regardless of $M, N,$ or $K$.

### Two Reduction Modes for Split Tiles

When a tile's $K$-iterations span multiple CTAs, Stream-K uses one of two reduction strategies:

| Mode | Mechanism | Pros | Cons |
| :--- | :--- | :--- | :--- |
| **Turnstile (In-Kernel)** | Non-first CTAs write partials to workspace and set a per-CTA flag; the first CTA (`k_start == 0`) polls flags with acquire loads, reduces in order, and runs the epilogue. | Single kernel launch; fuses epilogue; deterministic reduction order for fixed $P$. | Requires all $P$ CTAs to be co-resident on SMs to avoid spin-wait deadlock. |
| **Separate Reduction** | All split-tile CTAs write partials and exit; a small reduction kernel aggregates splits into $C$. | Deadlock-free even if $P > N_{\text{SM}}$; simpler scheduling. | Extra kernel launch latency and global memory round-trip for split tiles. |

> [!IMPORTANT]
> **Determinism**: Unlike `atomicAdd`, Stream-K's turnstile reduction sums partial tiles in a fixed `k_start` order for a given grid size $P$. This guarantees bitwise-reproducible results across runs on the same GPU, a critical property explored further in [Batch-Invariant Kernels](../04-modern-frontier/12-batch-invariant-kernels.md) and [Beating cuBLAS on H100](../04-modern-frontier/02-beating-cublas-on-h100.md).
