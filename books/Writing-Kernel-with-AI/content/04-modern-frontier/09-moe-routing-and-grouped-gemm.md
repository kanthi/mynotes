---
title: 'Mixture-of-Experts Kernels: Routing, Permutation, and Grouped GEMM'
---

# Mixture-of-Experts Kernels: Routing, Permutation, and Grouped GEMM

Sparse Mixture-of-Experts (MoE) layers decouple total parameter count from per-token FLOPs by routing each token to only $k \ll E$ experts (for example, $E = 64, k = 4$, or DeepSeek-V3's $E = 256, k = 8$). For a batch of $T$ tokens with hidden dimension $d_{\text{model}}$ and expert intermediate dimension $d_{\text{ff}}$, a SwiGLU MoE layer performs:

$$\text{FLOPs}_{\text{MoE}} = 6 \cdot T \cdot k \cdot d_{\text{model}} \cdot d_{\text{ff}}$$

While the compute per token is fixed by $k$, executing $E$ experts with a naive Python `for e in range(E):` loop over `torch.matmul` fails catastrophically on GPUs:
1. **Kernel launch overhead**: Launching $3E$ small GEMM/activation kernels per layer ($192\text{–}768$ launches per layer) saturates the CPU command queue.
2. **SM underutilization**: Each individual expert receives only $M_e \approx T k / E$ tokens—often $16\text{–}128$ rows—leaving most SMs idle between launches.
3. **Padding waste**: Padding every expert to $\max_e M_e$ to call `torch.bmm` wastes FLOPs and HBM bandwidth whenever token routing is imbalanced.

Production MoE inference and training pipelines eliminate all three bottlenecks using a four-stage fused execution model centered on a **Persistent Grouped GEMM** kernel.

## The Four-Stage MoE Execution Pipeline

Given input activations $X \in \mathbb{R}^{T \times d_{\text{model}}}$ and router weights $W_g \in \mathbb{R}^{d_{\text{model}} \times E}$:

1. **Fused Router & Top-$k$ Gating**: Compute routing logits $L = X W_g$, apply softmax (or sigmoid + bias), select the top-$k$ expert indices `topk_ids[T, k]` and normalized weights `topk_weights[T, k]` in a single kernel.
2. **Token Permutation (Histogram + Prefix Sum + Scatter)**:
   - Count tokens routed to each expert: `counts[e]` for $e \in \{0, \dots, E-1\}$.
   - Compute exclusive prefix sum `expert_offsets[0..E]` where `expert_offsets[e] = sum_{j < e} counts[j]`.
   - Scatter tokens into contiguous expert-sorted order $X_{\text{perm}} \in \mathbb{R}^{(T k) \times d_{\text{model}}}$, storing `scatter_idx[T, k]` so each token's $k$ replicas map back to their original row $t$.
3. **Grouped GEMM (SwiGLU FFN)**:
   - First grouped GEMM: compute $G_e = X_{\text{perm}}^{(e)} W_{\text{gate}}^{(e)}$ and $U_e = X_{\text{perm}}^{(e)} W_{\text{up}}^{(e)}$ (or a single fused $2 d_{\text{ff}}$-wide GEMM), followed by $H_e = \text{SiLU}(G_e) \odot U_e$.
   - Second grouped GEMM: compute $Y_{\text{perm}}^{(e)} = H_e W_{\text{down}}^{(e)}$ across all $E$ experts in **one** persistent kernel launch.
4. **Weighted Unpermutation (Gather-Reduce)**: Gather the $k$ expert outputs per token via `scatter_idx`, multiply by `topk_weights[t, i]`, and sum into $Y[t] = \sum_{i=0}^{k-1} g_{t, i} Y_{\text{perm}}[\text{scatter\_idx}[t, i]]$.

### Concrete Workload Numbers

Consider a decode/chunked-prefill step with $T = 4096$ tokens, $E = 64$ experts, $k = 4$, $d_{\text{model}} = 2048$, and $d_{\text{ff}} = 1024$:
- Total token-expert pairs: $T \cdot k = 16{,}384$.
- Mean tokens per expert: $\bar{M}_e = 16{,}384 / 64 = 256$ (with skewed experts ranging from $0$ to $\sim 700$).
- With tile size $B_M = 64, B_N = 128$, the second grouped GEMM ($N = d_{\text{model}} = 2048 \implies 16$ N-tiles) produces roughly $4 \times 16 = 64$ tiles per average expert, totaling $\approx 4{,}096$ tiles across all $64$ experts—enough to keep all $132$ SMs on an H100 saturated at $> 85\%$ utilization in a single kernel launch.

## Persistent Grouped GEMM Kernel Design

In a standard GEMM, `program_id(0)` and `program_id(1)` index a uniform rectangular grid $(M / B_M, N / B_N)$. In a Grouped GEMM, each expert $e$ has a different row count $M_e = \text{counts}[e]$, so the total number of output tiles for expert $e$ is:

$$T_e = \left\lceil \frac{M_e}{B_M} \right\rceil \cdot \left\lceil \frac{N}{B_N} \right\rceil$$

A **persistent kernel** launches a fixed grid of `num_sms` (e.g., $132$) thread blocks and loops over global tile indices `tile_idx = pid, pid + num_sms, ...` up to `total_tiles = sum_e T_e`. To map a linear `tile_idx` to `(expert_id, local_m_tile, local_n_tile)`, each block walks the `expert_offsets` / `counts` array (which has length $E \le 256$ and stays in L1/registers):

- Find `e` such that `cum_tiles[e] <= tile_idx < cum_tiles[e+1]`.
- Let `local_tile = tile_idx - cum_tiles[e]`.
- Compute `pid_m = local_tile // num_n_tiles` and `pid_n = local_tile % num_n_tiles`.
- Compute the expert's base row offset `row_start = expert_offsets[e] + pid_m * B_M`, clamping `offs_m < M_e` so out-of-bounds rows never bleed into expert $e + 1$.

> [!WARNING]
> Because `X_perm` packs all experts contiguously in a single `[T * k, K]` buffer, an unmasked load near the tail of expert $e$ will silently read rows belonging to expert $e + 1$. Always mask `A` loads and `C` stores against the expert's local row count `M_e`, not the global buffer length `T * k`.

### Triton Persistent Grouped GEMM Implementation

```python
import triton
import triton.language as tl


@triton.jit
def _grouped_gemm_persistent_kernel(
    A_ptr,          # [T * k, K] contiguous permuted activations
    B_ptr,          # [E, K, N] expert weights
    C_ptr,          # [T * k, N] output activations
    Offsets_ptr,    # [E + 1] exclusive prefix sum of token counts
    stride_am, stride_ak,
    stride_be, stride_bk, stride_bn,
    stride_cm, stride_cn,
    E: tl.constexpr,
    N: tl.constexpr,
    K: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_N: tl.constexpr,
    BLOCK_K: tl.constexpr,
    NUM_SMS: tl.constexpr,
):
    pid = tl.program_id(0)
    num_n_tiles = tl.cdiv(N, BLOCK_N)

    # Pre-scan expert tile ranges as we step through persistent tiles
    tile_idx = pid
    expert_idx = 0
    cum_tiles = 0

    # Compute total tiles and locate starting expert
    m_start = tl.load(Offsets_ptr)
    m_end = tl.load(Offsets_ptr + 1)
    expert_m = m_end - m_start
    expert_tiles = tl.cdiv(expert_m, BLOCK_M) * num_n_tiles

    while expert_idx < E:
        if tile_idx < cum_tiles + expert_tiles:
            local_tile = tile_idx - cum_tiles
            pid_m = local_tile // num_n_tiles
            pid_n = local_tile % num_n_tiles

            offs_m = pid_m * BLOCK_M + tl.arange(0, BLOCK_M)
            offs_n = pid_n * BLOCK_N + tl.arange(0, BLOCK_N)
            offs_k = tl.arange(0, BLOCK_K)
            mask_m = offs_m < expert_m
            mask_n = offs_n < N

            a_base = A_ptr + m_start * stride_am
            b_base = B_ptr + expert_idx * stride_be
            acc = tl.zeros([BLOCK_M, BLOCK_N], dtype=tl.float32)

            for k_start in range(0, K, BLOCK_K):
                k_offs = k_start + offs_k
                mask_k = k_offs < K
                a = tl.load(
                    a_base + offs_m[:, None] * stride_am + k_offs[None, :] * stride_ak,
                    mask=mask_m[:, None] & mask_k[None, :],
                    other=0.0,
                )
                b = tl.load(
                    b_base + k_offs[:, None] * stride_bk + offs_n[None, :] * stride_bn,
                    mask=mask_k[:, None] & mask_n[None, :],
                    other=0.0,
                )
                acc += tl.dot(a, b)

            c_base = C_ptr + m_start * stride_cm
            tl.store(
                c_base + offs_m[:, None] * stride_cm + offs_n[None, :] * stride_cn,
                acc.to(C_ptr.dtype.element_ty),
                mask=mask_m[:, None] & mask_n[None, :],
            )

            tile_idx += NUM_SMS
        else:
            cum_tiles += expert_tiles
            expert_idx += 1
            if expert_idx < E:
                m_start = m_end
                m_end = tl.load(Offsets_ptr + expert_idx + 1)
                expert_m = m_end - m_start
                expert_tiles = tl.cdiv(expert_m, BLOCK_M) * num_n_tiles
```

Because `tile_idx` increases monotonically by `NUM_SMS`, the `while` loop never backtracks—each SM advances `expert_idx` at most $E$ times across its entire lifetime, amortizing scheduling cost to near zero.

## Fusing Routing Weights and Load-Imbalance Mitigation

For `W_down`, multiplying each row by `topk_weights` can be fused directly into the `grouped_gemm_persistent_kernel` epilogue by passing a permuted `weights_perm[T * k]` vector and scaling `acc *= w[:, None]` before `tl.store`. This avoids reading and writing `C_ptr` an extra time in HBM before the final `scatter_add` reduction.

> [!TIP]
> When $E$ is large and batch size $T$ is small (e.g., $T = 1\text{–}32$ during low-latency decode), `expert_m` is often $1$ or $2$ tokens per active expert. In that regime, Grouped GEMM becomes memory-bandwidth bound on loading $W^{(e)}$ rather than compute bound—switching `BLOCK_M` from $64$ down to $16$ (the minimum Tensor Core `mma` M-dimension) prevents $75\%$ wasted register/shared-memory tile allocation.
