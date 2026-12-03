---
title: 'Batch-invariant kernels: why temperature-0 decoding is still nondeterministic'
---

# Batch-invariant kernels: why temperature-0 decoding is still nondeterministic

Setting `temperature=0` (greedy argmax decoding) in an LLM serving engine does not guarantee reproducible outputs. Even with identical weights, identical prompts, and a fixed random seed, sending the same request to an inference server at two different moments often yields diverging token sequences. The culprit is not hardware faults or uninitialized memory—it is **batch-dependent floating-point reduction order** inside GPU kernels, where concurrent server load alters how matrix multiplications and reductions partition work across streaming multiprocessors.

![Batch invariance: how floating-point non-associativity turns data-parallel vs split-reduction kernel dispatch under changing server load into user-facing nondeterminism](../../images/diagram-batch-invariant-kernels.svg)

## Floating-Point Non-Associativity as Fuel

IEEE 754 floating-point addition is commutative ($a \oplus b = b \oplus a$) but **not associative**:

$$(a \oplus b) \oplus c \neq a \oplus (b \oplus c)$$

Whenever two numbers of different magnitudes are summed, the smaller addend's low-order mantissa bits are shifted right and rounded to fit the larger exponent. Consider `bfloat16` (1 sign bit, 8 exponent bits, 7 explicit mantissa bits). At value $16.0 = 2^4$, the unit in the last place is:

$$\text{ulp}(16.0) = 2^{4 - 7} = 2^{-3} = 0.125$$

Half a ULP is $0.0625$. Because IEEE 754 round-to-nearest-even breaks ties toward an even least-significant mantissa bit (and $16.0$ has mantissa `0000000`, which is even):

$$(16.0 \oplus_{\text{bf16}} 0.0625) \oplus_{\text{bf16}} 0.0625 = 16.0 \oplus_{\text{bf16}} 0.0625 = 16.0$$

$$16.0 \oplus_{\text{bf16}} (0.0625 \oplus_{\text{bf16}} 0.0625) = 16.0 \oplus_{\text{bf16}} 0.125 = 16.125$$

Two mathematically identical sums differ by $0.125$ solely because the parentheses moved. Across a 4096-dimensional dot product or a 32-layer residual stream, a 1-ULP discrepancy in layer 1 grows into logit differences large enough to flip the `argmax` between two nearly tied tokens—and once one token diverges, autoregressive decoding forks onto an entirely different trajectory.

## How Server Load Changes Kernel Reduction Trees

In a continuous-batching serving engine (such as vLLM or SGLang), a user's request is grouped with whatever other requests happen to be active in that iteration. The resulting batch size $B$ changes from step to step based on server traffic. Standard GPU kernel libraries inspect $B$ at runtime and switch reduction strategies to maximize SM occupancy:

1. **GEMM dispatch (cuBLAS / Triton)**:
   - **Large $B$ (Data-Parallel)**: When $M = B$ is large enough that $(M / B_M) \times (N / B_N)$ tiles saturate all SMs (e.g., $\ge 132$ CTAs on H100), each CTA owns one output tile and loops sequentially over $K$ in chunks of $B_K$. Every row $i \in [0, B)$ experiences the exact same reduction tree along $K$.
   - **Small $B$ (Split-K / Stream-K)**: During decode ($B \in \{1, 2, 4\}$), $M / B_M = 1$, leaving most SMs idle. To fill the GPU, cuBLAS or Triton switches to **Split-K** (partitioning $K$ across $S_K$ CTAs that combine partial sums via a second reduction kernel or `atomicAdd`) or **Stream-K** (unevenly splitting $K$-slices across waves). Changing $B$ changes $S_K$, which changes the parenthesization of the $K$-reduction.
2. **RMSNorm / LayerNorm**:
   - At $B = 1$, a kernel may assign multiple CTAs or all warps in a CTA to reduce a single hidden vector of size $d_{\text{model}}$. At $B = 64$, each warp or CTA owns one row, altering the intra-warp/inter-warp reduction order.
3. **Attention (FlashDecoding / Split-KV)**:
   - Split-KV attention divides a sequence of length $L_{\text{kv}}$ into $P$ chunks across CTAs and merges partial `(m, l, O)` states in a combine kernel. When $B$ is small, $P$ is chosen aggressively high to fill SMs; when $B$ is large, $P = 1$ (standard FlashAttention).

Because $B$ is a function of *other users' traffic*, non-batch-invariant kernels leak server load directly into the numerical values of your output logits.

## Designing Batch-Invariant Kernels

A kernel $f(X)$ is **batch-invariant** if, for every row $i$ in batch $X \in \mathbb{R}^{B \times d}$ and any other batch $X' \in \mathbb{R}^{B' \times d}$ containing the same row $x_i$ at index $j$:

$$f(X)_i = f(X')_j \quad \text{(bit-for-bit identical)}$$

Achieving bit-for-bit batch invariance across an entire transformer forward pass requires enforcing a **fixed reduction topology** for every row, independent of $B$:

### 1. Data-Parallel GEMM Without Split-K or Stream-K

Every output tile $(M_i, N_j)$ must be computed by a single CTA iterating over $K$ with a fixed tile size $B_K$ and fixed accumulation order. Split-K and Stream-K must be disabled for all $B$. Even if $B = 1$ leaves 80% of SMs idle on a narrow projection, the single active CTA per output column executes the exact same `mma`/`wgmma` sequence over $K$ as it would at $B = 128$.

> [!WARNING]
> Even with Split-K disabled, `cuBLAS` may select different `B_M, B_N, B_K` tile shapes as $M = B$ crosses heuristic thresholds (e.g., $M \le 16$ vs $M > 16$). A different $B_K$ changes the `wgmma` accumulation cadence! True batch invariance requires locking a single `(B_M, B_N, B_K)` configuration across all $B$, or ensuring `B_K` and the MMA atom are invariant across selected tile sizes.

### 2. Row-Parallel RMSNorm

Assign one CTA (with a fixed `BLOCK_SIZE` and fixed `num_warps`) per token row $i \in [0, B)$, reducing across $d_{\text{model}}$ in a deterministic loop:

```python
import triton
import triton.language as tl


@triton.jit
def batch_invariant_rmsnorm_kernel(
    X_ptr, W_ptr, Y_ptr,
    stride_x, stride_y,
    D: tl.constexpr,
    eps: tl.constexpr,
    BLOCK_D: tl.constexpr,  # Fixed regardless of B!
):
    row = tl.program_id(0)
    x_row_ptr = X_ptr + row * stride_x
    y_row_ptr = Y_ptr + row * stride_y

    # Fixed chunked reduction order across D; independent of batch size B
    acc = tl.zeros((BLOCK_D,), dtype=tl.float32)
    for col_start in range(0, D, BLOCK_D):
        offs = col_start + tl.arange(0, BLOCK_D)
        mask = offs < D
        x = tl.load(x_row_ptr + offs, mask=mask, other=0.0).to(tl.float32)
        acc += x * x

    var = tl.sum(acc, axis=0) / D
    rstd = tl.rsqrt(var + eps)

    for col_start in range(0, D, BLOCK_D):
        offs = col_start + tl.arange(0, BLOCK_D)
        mask = offs < D
        x = tl.load(x_row_ptr + offs, mask=mask, other=0.0).to(tl.float32)
        w = tl.load(W_ptr + offs, mask=mask, other=0.0).to(tl.float32)
        tl.store(y_row_ptr + offs, (x * rstd * w).to(Y_ptr.dtype.element_ty), mask=mask)
```

Because `grid=(B,)`, `BLOCK_D`, and `num_warps` never change with $B$, `tl.sum(acc, axis=0)` executes the exact same butterfly warp-shuffle and shared-memory tree for row `row` whether $B = 1$ or $B = 512$.

### 3. Fixed Split-KV Attention

In FlashDecoding, split-KV parallelism can still be used *if and only if* the split-size $S_{\text{kv}}$ (number of KV tokens per split, e.g., $S_{\text{kv}} = 256$) is fixed independent of $B$. If $L_{\text{kv}} = 2048$, the attention reduction always partitions KV into $2048 / 256 = 8$ chunks and combines them in index order $0, 1, \dots, 7$ in the merge kernel, whether $B = 1$ or $B = 64$. What breaks invariance is choosing `num_splits = f(B, num_SMs)` dynamically.

> [!IMPORTANT]
> In paged KV caches, chunked prefill can also break invariance if a prompt's KV blocks are processed in different tile boundaries than during single-shot prefill. Fixed tile size $B_N$ aligned to page size ensures identical `(m, l, O)` online-softmax updates.

## Quantifying the Cost of Determinism

Disabling Split-K and locking tile shapes trades small-batch latency for exact reproducibility:

| Workload Regime | Standard Dynamic Dispatch | Batch-Invariant Kernels | Overhead |
| :--- | :--- | :--- | :--- |
| **Decode $B = 1$** | Split-K saturates 132 SMs | Data-parallel leaves SMs underutilized | $+15\%$ to $+35\%$ latency |
| **Decode $B \ge 32$** | Data-parallel | Data-parallel (fixed `B_K`) | $< 5\%$ latency |
| **Prefill ($N \ge 512$)** | Data-parallel | Data-parallel (fixed `B_K`) | $< 2\%$ throughput |

For reinforcement learning with verifiable rewards (RLVR)—where on-policy rollouts must match log-probabilities computed during training—or regulated evaluation suites, a $<5\%$–$20\%$ throughput tax eliminates training-inference policy mismatch and guarantees bit-exact reproducibility across every batch size.
