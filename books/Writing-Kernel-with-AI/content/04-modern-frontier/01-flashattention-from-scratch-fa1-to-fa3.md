---
title: FlashAttention from Scratch (FA1 → FA2 → FA3)
---

# FlashAttention from Scratch (FA1 → FA2 → FA3)

Standard scaled dot-product attention computes:

$$S = \frac{Q K^\top}{\sqrt{d}}, \quad P = \text{softmax}(S), \quad O = P V$$

where $Q, K, V, O \in \mathbb{R}^{N \times d}$ per head. Materializing $S$ and $P$ in HBM requires $\mathcal{O}(N^2)$ memory and $\mathcal{O}(N^2)$ HBM bandwidth. For $N = 8192$ and $d = 128$ in `fp16`, $S$ and $P$ each consume $128\text{ MB}$ per head per layer, while the Tensor Core FLOPs for $QK^\top$ and $PV$ take microseconds. Attention is overwhelmingly **HBM-bandwidth bound** unless $S$ and $P$ stay entirely in on-chip SRAM (shared memory and registers).

FlashAttention solves this by tiling $Q, K, V$ into SRAM and computing exact softmax incrementally across tiles without ever writing $S$ or $P$ to HBM.

## Online Softmax: Exact Tiled Derivation

Standard row-wise softmax over a vector $x \in \mathbb{R}^N$ requires three passes (or two if $x$ is cached): find $m = \max_j x_j$, compute $\ell = \sum_j e^{x_j - m}$, and normalize $e^{x_j - m} / \ell$.

To fuse softmax with tiled matrix multiplication, split $x$ into blocks $x^{(1)}, x^{(2)}, \dots, x^{(T_c)}$. Suppose after processing blocks $1 \dots j-1$, we hold the running maximum $m_{j-1}$, the running unnormalized denominator $\ell_{j-1}$, and the running unnormalized output accumulator $O_{j-1}$:

$$m_{j-1} = \max_{k < j} \max(x^{(k)}), \quad \ell_{j-1} = \sum_{k < j} \sum_t e^{x^{(k)}_t - m_{j-1}}, \quad O_{j-1} = \sum_{k < j} e^{x^{(k)} - m_{j-1}} V^{(k)}$$

When block $j$ arrives with local scores $S^{(j)} = Q_i K_j^\top / \sqrt{d}$:

1. Compute the block maximum and update the global running maximum:
   $$m_j = \max\left(m_{j-1},\ \text{rowmax}(S^{(j)})\right)$$
2. Compute the correction factor $\alpha_j = e^{m_{j-1} - m_j} \in (0, 1]$ and the shifted block exponentials $\tilde{P}^{(j)} = e^{S^{(j)} - m_j}$.
3. Rescale the previous denominator and accumulate the current block:
   $$\ell_j = \alpha_j \ell_{j-1} + \text{rowsum}(\tilde{P}^{(j)})$$
4. Rescale the previous output accumulator and add the current $V_j$ contribution:
   $$O_j = \text{diag}(\alpha_j) O_{j-1} + \tilde{P}^{(j)} V_j$$

After the final block $T_c$, a single epilogue division produces the exact attention output:

$$O = \text{diag}(\ell_{T_c})^{-1} O_{T_c}$$

> [!NOTE]
> Keeping $O_j$ unnormalized inside the loop (rescaling only by $\alpha_j = e^{m_{j-1} - m_j}$ and dividing by $\ell_{T_c}$ once at the end) was introduced in FlashAttention-2. It eliminates $\text{diag}(\ell_j)^{-1}$ divisions from the inner loop and preserves precision in `fp32` accumulators.

### Replacing `exp` with `exp2`

On NVIDIA GPUs, `exp(x)` compiles to multiple instructions (`FMUL` by $\log_2 e$ followed by `MUFU.EX2` plus range-reduction overhead). Pre-multiplying the attention scale by $\log_2 e$:

$$\text{scale}_{\log 2} = \frac{1}{\sqrt{d} \cdot \ln 2} \approx \frac{1.44269504}{\sqrt{d}}$$

allows the inner loop to compute $2^{S^{(j)} \cdot \text{scale}_{\log 2} - m_j \cdot \log_2 e}$ directly with a single `MUFU.EX2` instruction per element.

## Architectural Evolution: FA1 → FA2 → FA3

While the mathematical recurrence is identical, the thread-block mapping, register layout, and hardware scheduling changed radically across generations:

| Dimension | FlashAttention-1 (2022) | FlashAttention-2 (2023) | FlashAttention-3 (2024–2025, Hopper) |
| :--- | :--- | :--- | :--- |
| **Target Hardware** | Ampere (`sm_80`) | Ampere / Ada (`sm_80`/`sm_89`) | Hopper (`sm_90a`) |
| **Loop Order** | Outer: $K, V$; Inner: $Q$ | Outer: $Q$; Inner: $K, V$ | Outer: $Q$; Inner: $K, V$ (persistent) |
| **Parallelism** | `(batch, heads)` | `(batch, heads, Q_blocks)` | Persistent CTA grid over SM count |
| **Warp Partitioning** | Split-$K$ (requires SMEM reduction of $O$) | Split-$Q$ (each warp owns independent $Q$ rows) | Warp-specialized Producer + Consumer WGs |
| **Tensor Core / Softmax Overlap** | Sequential | Sequential | Ping-pong `WGMMA` + `MUFU.EX2` overlap |
| **Data Movement** | `cp.async` | `cp.async` | TMA (`cp.async.bulk.tensor`) + `mbarrier` |
| **Peak FP16 Utilization** | ~25–35% of Tensor Core peak | ~50–70% of Tensor Core peak | ~75–85% of H100 peak (~740+ TFLOPS) |

### Why FA1 Left Performance on the Table

FA1 placed $K, V$ in the outer loop and $Q$ in the inner loop. Every inner-loop step had to load $Q_i$, update $O_i$, and write $O_i, m_i, \ell_i$ back to HBM. Furthermore, parallelizing only over `batch * heads` starved SMs whenever `batch * heads < num_SMs` (common in long-context inference).

### FA2: Loop Inversion and Split-Q Warp Mapping

FA2 inverted the loop order: each CTA owns a fixed tile $Q_i$ (e.g., $B_r = 128$ rows) and streams $K_j, V_j$ tiles ($B_c = 64$ or $128$) through shared memory. Because $Q_i$ and $O_i$ never leave registers during the $K/V$ sweep, HBM writes drop to a single store in the epilogue.

Inside the CTA, FA2 partitions the $B_r$ rows of $Q_i$ across $W$ warps (Split-$Q$):

- Warp $w$ owns rows $[w \cdot B_r / W,\ (w+1) \cdot B_r / W)$ of $Q_i$, $S_{ij}$, and $O_i$.
- All warps share the same $K_j, V_j$ tiles in SMEM.
- Because warps own disjoint rows of $O_i$, they **never** need to synchronize or reduce $O_i$ through shared memory.

For **causal attention** ($q \ge k$), FA2 classifies each $(Q_i, K_j)$ block pair into three regimes:
1. **Strictly below diagonal** ($q_{\min} \ge k_{\max}$): compute with zero masking.
2. **Diagonal boundary** ($q_{\min} < k_{\max}$ and $q_{\max} \ge k_{\min}$): apply causal mask `-inf` before `rowmax`.
3. **Strictly above diagonal** ($q_{\max} < k_{\min}$): skip the entire $K_j, V_j$ iteration, cutting FLOPs by ~50%.

### FA3: Hopper Asynchrony, Ping-Pong Scheduling, and FP8

On Ampere (`sm_80`), FP16 Tensor Cores deliver 312 TFLOPS and CUDA cores (`MUFU.EX2`) deliver ~19.5 TFLOPS (a $16:1$ ratio). On Hopper H100 (`sm_90a`), FP16 `WGMMA` delivers 989 TFLOPS while `MUFU.EX2` delivers ~33 TFLOPS (a $30:1$ ratio). In FA2, Tensor Cores sit idle while warps execute `MUFU.EX2` for softmax, turning softmax into a 25–30% bottleneck.

FA3 eliminates this bottleneck with three Hopper-specific techniques:

1. **Producer-Consumer Warp Specialization**: One warp group (128 threads, reduced to ~24–40 registers via `setmaxnreg.dec`) issues asynchronous TMA copies for $K_j, V_j$ into a circular SMEM ring buffer, guarded by `mbarrier` phase-parity flags.
2. **Inter-Warpgroup Ping-Pong Scheduling**: Two consumer warp groups (WG1 and WG2, each allocated ~232 registers via `setmaxnreg.inc`) process alternating $Q$ tiles or alternating stages, synchronized via `bar.sync` barriers so that while WG1 executes `wgmma.mma_async` on Tensor Cores, WG2 executes `MUFU.EX2` softmax on CUDA cores.
3. **Intra-Warpgroup $QK^\top$ / Softmax Overlap**: Within a single iteration, `WGMMA` for $P_{j} V_j$ executes asynchronously while the warp group computes softmax on $S_{j+1} = Q K_{j+1}^\top$.
4. **Block-Quantized FP8 with Incoherent Processing**: For FP8 (`e4m3`), FA3 supports per-block scaling and applies a fast random orthogonal/Hadamard transform to $Q$ and $K$ (since $(Q H)(K H)^\top = Q (H H^\top) K^\top = Q K^\top$) to spread activation outliers evenly before quantization, reducing numerical error by an order of magnitude.

## Reference Online-Softmax Kernel (Triton)

The following Triton kernel implements the FA2 algorithm with `exp2` scaling, deferred normalization, and causal block skipping:

```python
import triton
import triton.language as tl

@triton.jit
def flash_attn_fwd_kernel(
    Q, K, V, Out,
    stride_qz, stride_qh, stride_qm, stride_qk,
    stride_kz, stride_kh, stride_kn, stride_kk,
    stride_vz, stride_vh, stride_vn, stride_vk,
    stride_oz, stride_oh, stride_om, stride_ok,
    N_CTX,
    sm_scale_log2: tl.constexpr,
    HEAD_DIM: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_N: tl.constexpr,
    IS_CAUSAL: tl.constexpr,
):
    start_m = tl.program_id(0)
    off_hz = tl.program_id(1)
    # Assume batch=1 or packed (Z, H) indexing passed via off_hz
    q_offset = off_hz * stride_qh
    k_offset = off_hz * stride_kh
    v_offset = off_hz * stride_vh
    o_offset = off_hz * stride_oh

    offs_m = start_m * BLOCK_M + tl.arange(0, BLOCK_M)
    offs_n = tl.arange(0, BLOCK_N)
    offs_d = tl.arange(0, HEAD_DIM)

    q_ptrs = Q + q_offset + offs_m[:, None] * stride_qm + offs_d[None, :] * stride_qk
    q = tl.load(q_ptrs, mask=offs_m[:, None] < N_CTX, other=0.0)

    # Running online-softmax state in fp32 registers
    m_i = tl.full([BLOCK_M], float("-inf"), dtype=tl.float32)
    l_i = tl.zeros([BLOCK_M], dtype=tl.float32)
    acc = tl.zeros([BLOCK_M, HEAD_DIM], dtype=tl.float32)

    hi = (start_m + 1) * BLOCK_M if IS_CAUSAL else N_CTX
    hi = tl.minimum(hi, N_CTX)

    for start_n in range(0, hi, BLOCK_N):
        cols = start_n + offs_n
        k_ptrs = K + k_offset + offs_d[:, None] * stride_kk + cols[None, :] * stride_kn
        v_ptrs = V + v_offset + cols[:, None] * stride_vn + offs_d[None, :] * stride_vk

        k = tl.load(k_ptrs, mask=cols[None, :] < N_CTX, other=0.0)
        v = tl.load(v_ptrs, mask=cols[:, None] < N_CTX, other=0.0)

        # S_ij = Q_i @ K_j^T * (1 / (sqrt(d) * ln(2)))
        qk = tl.dot(q, k) * sm_scale_log2
        if IS_CAUSAL:
            causal_mask = offs_m[:, None] >= cols[None, :]
            qk = tl.where(causal_mask & (cols[None, :] < N_CTX), qk, float("-inf"))
        else:
            qk = tl.where(cols[None, :] < N_CTX, qk, float("-inf"))

        m_ij = tl.maximum(m_i, tl.max(qk, axis=1))
        p = tl.math.exp2(qk - m_ij[:, None])
        alpha = tl.math.exp2(m_i - m_ij)

        l_i = l_i * alpha + tl.sum(p, axis=1)
        acc = acc * alpha[:, None] + tl.dot(p.to(v.dtype), v)
        m_i = m_ij

    # Epilogue normalization
    acc = acc / l_i[:, None]
    o_ptrs = Out + o_offset + offs_m[:, None] * stride_om + offs_d[None, :] * stride_ok
    tl.store(o_ptrs, acc.to(Out.dtype.element_ty), mask=offs_m[:, None] < N_CTX)
```

For further reading on how this kernel was extended to Blackwell (`sm_100a`) with TMEM and `tcgen05.mma`, see [FlashAttention-4](06-flashattention-4.md).
