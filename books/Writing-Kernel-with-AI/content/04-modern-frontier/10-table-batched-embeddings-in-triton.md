---
title: 'Table-Batched Embeddings in Triton: Gather, Pool, and Run-Length Backward'
---

# Table-Batched Embeddings in Triton: Gather, Pool, and Run-Length Backward

Large-scale recommendation models (DLRMs) and sparse-feature architectures evaluate tens to hundreds of categorical embedding tables per forward pass. Launching one `torch.nn.EmbeddingBag` kernel per table saturates the GPU command processor with kernel launch overhead while leaving HBM bandwidth underutilized on small tables. Table-batched embeddings (TBE) pack all $T$ tables into a single contiguous weight tensor $W \in \mathbb{R}^{M \times D}$ and process all lookups in a single fused kernel, followed in training by a sorted run-length backward pass that eliminates atomic contention on Zipfian-distributed hot rows and fuses the optimizer step directly into the gradient reduction.

## Memory Layout and Roofline

Consider $T$ embedding tables where table $t \in \{0, \dots, T-1\}$ has $E_t$ rows of dimension $D$. Rather than storing $T$ separate tensors, TBE concatenates them along the row axis into a flat buffer $W$ of shape $(M, D)$ where $M = \sum_{t=0}^{T-1} E_t$, accompanied by a prefix-sum offset array `table_offsets` of length $T + 1$ with $\text{table\_offsets}[0] = 0$ and $\text{table\_offsets}[t+1] = \text{table\_offsets}[t] + E_t$.

For a mini-batch of size $B$, each $(t, b)$ pair defines a *bag* of variable length $L_{t,b} \ge 0$ (the pooling factor). All bags are packed in CSR format:

- `indices`: 1D `int64` (or `int32`) tensor of length $N_{\text{idx}} = \sum_{t,b} L_{t,b}$ containing local row IDs within each table.
- `offsets`: 1D `int64` tensor of length $T \cdot B + 1$ in table-major order, where bag $(t, b)$ spans slice `indices[offsets[t*B + b] : offsets[t*B + b + 1]]`.
- `per_sample_weights` (optional): 1D `float32` tensor of length $N_{\text{idx}}$ for weighted sum pooling.

Because each row lookup performs at most $D$ multiply-adds (weighted sum) or $D$ additions (unweighted sum) per $D \cdot \text{sizeof}(\text{dtype})$ bytes loaded from $W$, the arithmetic intensity is:

$$\text{AI} = \frac{2 D \text{ FLOPs}}{D \cdot b_w \text{ bytes}} = \frac{2}{b_w} \text{ FLOP/byte}$$

For `fp16` ($b_w = 2$ bytes), $\text{AI} = 1.0\text{ FLOP/byte}$; for `int8` ($b_w = 1$ byte), $\text{AI} = 2.0\text{ FLOP/byte}$. On an H100 SXM ($3350\text{ GB/s}$ HBM3 bandwidth, $989\text{ TFLOPS}$ FP16 Tensor Core, ridge point $\approx 295\text{ FLOP/byte}$), TBE is strictly memory-bandwidth and latency bound. Every optimization targets coalesced $D$-dimension vectorization, L2 cache reuse on hot rows, and avoiding redundant HBM round-trips.

> [!NOTE]
> Packing $W$ with $D$ aligned to 128 bytes (for example, $D \in \{64, 128, 256\}$ in `fp16`/`bf16`) ensures that a single warp or thread block loading row $W[r, :]$ issues aligned 128-byte cache-line transactions with zero wasted sector reads.

## Fused Gather-and-Pool Forward Kernel in Triton

In the forward pass, each Triton program instance owns one bag $(t, b)$—or a tile along $D$ if $D > \text{BLOCK\_D}$. Using a 2D grid `(B, T)` (or 1D grid `T * B`), the kernel resolves the bag's range `[start, end)`, iterates over the indices in that range, translates each local row ID to its global row ID `table_offsets[t] + row_id`, accumulates in `fp32` registers, and optionally divides by `max(end - start, 1)` for `mean` pooling.

```python
import torch
import triton
import triton.language as tl


@triton.jit
def tbe_forward_kernel(
    W_ptr,               # (M, D) packed embedding weights
    indices_ptr,         # (N_idx,) local row indices
    offsets_ptr,         # (T * B + 1,) CSR bag offsets
    table_offsets_ptr,   # (T + 1,) global row offset per table
    out_ptr,             # (B, T, D) output activations
    B: tl.constexpr,
    D: tl.constexpr,
    BLOCK_D: tl.constexpr,
    MEAN_POOL: tl.constexpr,
):
    bag_id = tl.program_id(0)
    t = bag_id // B
    b = bag_id % B

    start = tl.load(offsets_ptr + bag_id)
    end = tl.load(offsets_ptr + bag_id + 1)
    table_base = tl.load(table_offsets_ptr + t)

    d_offs = tl.arange(0, BLOCK_D)
    d_mask = d_offs < D
    acc = tl.zeros((BLOCK_D,), dtype=tl.float32)

    for idx_pos in range(start, end):
        local_row = tl.load(indices_ptr + idx_pos)
        global_row = table_base + local_row
        row_ptrs = W_ptr + global_row * D + d_offs
        val = tl.load(row_ptrs, mask=d_mask, other=0.0).to(tl.float32)
        acc += val

    if MEAN_POOL:
        count = tl.maximum(end - start, 1)
        acc = acc / count.to(tl.float32)

    # Output layout: (B, T, D) so downstream MLP sees contiguous (B, T * D)
    out_ptrs = out_ptr + (b * tl.num_programs(0) // B + t) * D + d_offs
    tl.store(out_ptrs, acc.to(out_ptr.dtype.element_ty), mask=d_mask)
```

Notice the output transpose built into the store address: `offsets` is indexed in table-major order `(t, b)` so all bags of table $t$ share the same `table_base` and exhibit spatial locality in $W$, while `out` is written in batch-major order `(B, T, D)` so downstream interaction layers (such as DCNv2 or self-attention over $T$ feature tokens) can consume `out.view(B, T * D)` without a separate transpose kernel.

> [!TIP]
> For large tables where cold rows thrash L2, pass `eviction_policy="evict_first"` on the `tl.load` from `W_ptr` when `E_t` exceeds L2 capacity, or keep default caching when pooling factors are high and hot rows recur within the same wave of CTAs.

## Why Naive Atomic Backward Fails on Zipfian Workloads

For unweighted sum pooling $y_{t,b} = \sum_{k \in \text{bag}(t,b)} W_{g(k)}$, the backward gradient with respect to row $r$ of $W$ is the sum of upstream gradients $\nabla_{y_{t,b}} L$ over every bag $(t, b)$ that referenced row $r$:

$$\nabla_{W_r} L = \sum_{(t,b) : r \in \text{bag}(t,b)} \nabla_{y_{t,b}} L$$

A naive backward kernel launches one program per entry in `indices` and calls `tl.atomic_add(grad_W_ptr + global_row * D + d_offs, grad_y)`. This fails catastrophically on real recommendation data because categorical IDs follow a Zipfian (power-law) distribution:

$$p(r) \propto \frac{1}{(r + 1)^\alpha}, \quad \alpha \in [1.0, 1.2]$$

With $B = 2048$ and pooling factor $P = 20$, the top few rows (such as default/missing-value buckets or popular items) can appear thousands of times in a single batch. All threads targeting those rows serialize on the same L2 cache-line atomic unit, turning an $O(1)$ parallel write into $O(B \cdot P)$ sequential read-modify-writes and degrading backward throughput by $10\times$–$50\times$.

## Run-Length Encoded Backward with Radix Sort

To eliminate atomic contention, TBE decouples *index grouping* from *gradient reduction* using a three-stage sorted run-length pipeline:

1. **Flatten `(global_row, bag_id)` pairs**: Expand `offsets` into an array of length $N_{\text{idx}}$ mapping each lookup position $p \in [0, N_{\text{idx}})$ to its `global_row[p]` and `bag_id[p]`.
2. **Radix sort by `global_row`**: Sort the `global_row` keys alongside `bag_id` payloads (using `torch.sort` or a CUB DeviceRadixSort). After sorting, all occurrences of any row $r$ form a contiguous *run* in `[0, N_idx)`.
3. **Segmented run-length reduction in Triton**: Partition the sorted array into fixed tiles of `BLOCK_N` entries (for example, `BLOCK_N = 64` or `128`). Within each tile, a CTA reads `BLOCK_N` sorted `(global_row, bag_id)` pairs, loads their upstream gradients $\nabla_{y_{\text{bag}}} L$, and accumulates within each contiguous run in registers.

```python
@triton.jit
def tbe_run_length_backward_kernel(
    sorted_rows_ptr,     # (N_idx,) sorted global row IDs
    sorted_bags_ptr,     # (N_idx,) corresponding bag IDs (t * B + b)
    grad_out_ptr,        # (B, T, D) upstream gradients
    grad_W_ptr,          # (M, D) accumulated weight gradients (zero-initialized)
    N_idx,
    B: tl.constexpr,
    T: tl.constexpr,
    D: tl.constexpr,
    BLOCK_N: tl.constexpr,
    BLOCK_D: tl.constexpr,
):
    tile_id = tl.program_id(0)
    start = tile_id * BLOCK_N
    end = tl.minimum(start + BLOCK_N, N_idx)

    d_offs = tl.arange(0, BLOCK_D)
    d_mask = d_offs < D

    acc = tl.zeros((BLOCK_D,), dtype=tl.float32)
    prev_row = tl.full((), -1, dtype=tl.int64)

    for pos in range(start, end):
        row = tl.load(sorted_rows_ptr + pos)
        bag = tl.load(sorted_bags_ptr + pos)
        t = bag // B
        b = bag % B

        g_ptr = grad_out_ptr + (b * T + t) * D + d_offs
        g_val = tl.load(g_ptr, mask=d_mask, other=0.0).to(tl.float32)

        if pos == start:
            prev_row = row
            acc = g_val
        elif row == prev_row:
            acc += g_val
        else:
            # Flush completed run for prev_row; at most one atomic per unique row in tile
            tl.atomic_add(grad_W_ptr + prev_row * D + d_offs, acc, mask=d_mask)
            prev_row = row
            acc = g_val

    if start < end:
        tl.atomic_add(grad_W_ptr + prev_row * D + d_offs, acc, mask=d_mask)
```

When a hot row spans $k$ consecutive tiles, $k$ CTAs each issue *one* `tl.atomic_add` instead of $k \cdot \text{BLOCK\_N}$ atomics—a `BLOCK_N`-fold reduction in atomic traffic (e.g., $64\times$ to $128\times$). All cold rows (run length $1$) are still flushed in a single pass without launching a separate kernel.

> [!IMPORTANT]
> For `MEAN_POOL` forward passes, each loaded `g_val` is scaled by `1.0 / max(bag_len, 1)` before accumulation into `acc`. Storing `bag_len` (or computing `offsets[bag + 1] - offsets[bag]` on the fly) keeps the backward pass exact without extra memory allocation.

## Fused Optimizer Update (Row-Wise AdaGrad / SGD)

Materializing `grad_W` of shape $(M, D)$ is wasteful when $M$ is tens of millions of rows and only $N_{\text{unique}} \le N_{\text{idx}}$ rows are touched per step. Production TBE implementations (following FBGEMM's Split-Table Batched Embeddings) fuse the optimizer update directly into the run-length flush, eliminating `grad_W` altogether.

For row-wise AdaGrad with learning rate $\eta$ and per-row squared-gradient state $m_r \in \mathbb{R}$ (a single scalar per row rather than a full $D$-vector):

$$g_r = \text{acc}_r, \qquad m_r \leftarrow m_r + \frac{1}{D} \|g_r\|_2^2, \qquad W_r \leftarrow W_r - \frac{\eta}{\sqrt{m_r} + \epsilon} g_r$$

If a row's run fits entirely inside one tile (detected by checking `sorted_rows[start - 1] != row` and `sorted_rows[end] != row`), the CTA updates $m_r$ and $W_r$ directly with standard `tl.load`/`tl.store`—zero atomics. Only runs that straddle a tile boundary fall back to a small staging buffer or atomic reduction before the optimizer update.

### Concrete Traffic Comparison

Consider $B = 2048$, $T = 64$ tables, $D = 128$ (`fp16`), average pooling factor $P = 20$, so $N_{\text{idx}} = 2048 \times 64 \times 20 = 2,621,440$ lookups, with $N_{\text{unique}} \approx 500,000$ unique rows touched per step:

| Stage | Naive Atomic Backward | Run-Length Backward (Separate Optimizer) | Run-Length + Fused Row-Wise AdaGrad |
| :--- | :--- | :--- | :--- |
| Index sort (`int64` key + `int32` bag) | $0\text{ MB}$ | $\approx 63\text{ MB}$ (2 radix passes) | $\approx 63\text{ MB}$ |
| Read `grad_out` ($128 \times 2\text{ B}$ per lookup) | $671\text{ MB}$ | $671\text{ MB}$ (cached in L2 by `bag`) | $671\text{ MB}$ |
| Gradient write to `grad_W` | $2.62\text{M}$ atomics ($> 1.3\text{ GB}$ serialized) | $\le 540\text{k}$ flushes ($\approx 138\text{ MB}$) | $0\text{ MB}$ (`grad_W` eliminated) |
| Optimizer read + write on $W$ ($N_{\text{unique}}$ rows) | $2 \times 128\text{ MB} = 256\text{ MB}$ | $2 \times 128\text{ MB} = 256\text{ MB}$ | $256\text{ MB}$ (fused in-place) |
| **Bottleneck** | **Atomic serialization on hot rows** | **HBM bandwidth on `grad_W` + optimizer** | **Single-pass HBM weight update** |

By trading a lightweight radix sort on `(row, bag)` indices ($O(N_{\text{idx}})$ on 8-byte/4-byte scalars) for a $100\times$ reduction in vector atomic contention and eliminating `grad_W` materialization, run-length fused TBE sustains near-peak HBM bandwidth regardless of how skewed the input ID distribution becomes.
