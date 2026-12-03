---
title: 'DeepSeek: FlashMLA & DeepGEMM'
---
# DeepSeek: FlashMLA & DeepGEMM

DeepSeek-V3 and R1 introduced two open-source Hopper (`sm_90a`) kernel libraries—**FlashMLA** and **DeepGEMM**—that demonstrate how modern AI-assisted and first-principles kernel engineering strip away framework abstraction layers in favor of hardware-exact specialization. Rather than relying on monolithic ahead-of-time (AOT) template libraries like cuBLAS or CUTLASS's full C++ template hierarchy, both projects achieve state-of-the-art utilization through **architectural co-design** (Multi-Head Latent Attention) and **lightweight runtime JIT specialization**.

## Multi-Head Latent Attention (MLA) and Weight Absorption

Standard Multi-Head Attention (MHA) and Grouped-Query Attention (GQA) cache explicit Key and Value tensors $K, V \in \mathbb{R}^{n_h \times d_h}$ per token, making long-context decoding strictly HBM-bandwidth bound. **Multi-Head Latent Attention (MLA)** compresses the KV representation into a single low-rank latent vector $c_t^{\text{KV}} \in \mathbb{R}^{d_c}$ ($d_c = 512$ in DeepSeek-V3) alongside a decoupled Rotary Position Embedding (RoPE) key $k_t^R \in \mathbb{R}^{d_r}$ ($d_r = 64$):

$$c_t^{\text{KV}} = W^{\text{DKV}} h_t, \qquad k_t^C = W^{\text{UK}} c_t^{\text{KV}}, \qquad v_t^C = W^{\text{UV}} c_t^{\text{KV}}$$

During autoregressive decoding, naively reconstructing $k_t^C$ and $v_t^C$ for every cached token would still require $2 \cdot n_h \cdot d_h$ memory traffic. Instead, MLA **absorbs** the up-projection matrices $W^{\text{UK}}$ into $W^{\text{Q}}$ and $W^{\text{UV}}$ into the output projection $W^{\text{O}}$:

$$q_t^C \cdot (k_j^C)^T = \left(h_t W^{\text{Q}}\right) \left(W^{\text{UK}} c_j^{\text{KV}}\right)^T = \underbrace{\left(h_t W^{\text{Q}} (W^{\text{UK}})^T\right)}_{\tilde{q}_t^C \in \mathbb{R}^{n_h \times d_c}} (c_j^{\text{KV}})^T$$

With absorption, the KV cache stores **only** the concatenated vector $[c_j^{\text{KV}};\, k_j^R] \in \mathbb{R}^{576}$ per token—shared across all $n_h = 128$ query heads! This reduces KV cache memory by $>93\%$ compared to MHA and converts decode attention into a **Matrix-Vector / High-Arithmetic-Intensity GQA** kernel with:
- **Asymmetric head dimensions:** $d_{qk} = d_c + d_r = 576$ (for $QK^T$) and $d_v = d_c = 512$ (for $PV$).
- **Effective group size $128$:** All 128 query heads share the same single $576$-element KV vector per cached token, raising arithmetic intensity from $1\text{ FLOP/byte}$ (standard MHA decode) to $\sim 128\text{ FLOP/byte}$—nearly reaching Hopper's Tensor Core compute regime even at batch size $B = 1$.

## FlashMLA: Hopper Paged-KV Decoding Architecture

Standard FlashAttention kernels assume $d_{qk} = d_v \le 256$. FlashMLA targets the exact MLA decode geometry ($d_{qk} = 576$, $d_v = 512$, `block_size = 64` paged KV cache) on Hopper (`sm_90a`) using three key mechanisms:

### 1. Persistent Load-Balanced Split-KV Scheduling (`get_mla_metadata`)

In variable-length serving batches, sequence lengths $L_b$ vary wildly across requests. Assigning one CTA per batch item leaves SMs idle on short sequences while long sequences bottleneck the wave. FlashMLA splits long sequences across multiple SMs (**Split-KV**, see [Flash-Decoding and Split-KV](../04-modern-frontier/08-flash-decoding-split-kv.md)) using a precomputed host/device metadata schedule (`get_mla_metadata`):
- Each SM receives a deterministic list of `(batch_idx, split_start_block, split_end_block)` work units packed to equalize total KV blocks per SM across all 132 H100 SMs.
- When a sequence is split across multiple SMs, each split writes its partial output $O_{\text{split}} \in \mathbb{R}^{n_h \times 512}$ and log-sum-exp $L_{\text{split}} \in \mathbb{R}^{n_h}$ to a scratch buffer, followed by a lightweight final reduction kernel using online softmax rescaling.

### 2. Asymmetric `wgmma` + Warp-Group Specialization

With $d_{qk} = 576 = 9 \times 64$ and $n_h = 128$ (or $64$ per TP=2 rank), FlashMLA organizes each CTA into **producer** and **consumer** warp groups:
- **Producer warp group:** Issues TMA (`cp.async.bulk.tensor`) loads for the next $64$-token paged KV block (`[64, 576]`), overlapping HBM latency with compute.
- **Consumer warp groups:** Execute `wgmma.mma_async` for $Q K^T$ across $d_{qk} = 576$, compute online softmax in FP32 registers, and immediately issue `wgmma` for $P V$ using only the first $512$ columns ($c_j^{\text{KV}}$) of the same SMEM buffer—reusing the loaded latent cache without a second HBM read.

> [!NOTE]
> Because `c_j^KV` serves as both the content key ($K_{[:, :512]}$) and the value ($V = K_{[:, :512]}$), FlashMLA loads the $576$-wide KV page from HBM **once** per tile instead of loading separate $K$ and $V$ tensors, halving HBM traffic relative to standard attention.

## DeepGEMM: ~300-Line JIT FP8 GEMM for Hopper

**DeepGEMM** is a minimalist FP8 GEMM library (~300 lines of core CUDA device code plus a lightweight Python JIT compiler) designed specifically for Hopper (`sm_90a`) with fine-grained $1 \times 128$ activation and $128 \times 128$ weight scaling.

### Why Runtime JIT Beats AOT Template Specialization

Traditional C++ template libraries (CUTLASS, cuBLASLt) compile hundreds of kernel variants ahead of time for fixed tile shapes and stride alignments. DeepGEMM instead **JIT-compiles** a specialized CUDA kernel on first encounter of a `(N, K, block_m, block_n, num_stages)` signature using `nvcc` / NVRTC and caches the compiled `.cubin`:
- `N`, `K`, tile sizes, and `num_stages` become compile-time `constexpr` constants, enabling the compiler to unroll loops, eliminate dynamic boundary branches, and allocate exact register/SMEM budgets.
- TMA tensor map descriptors (`CUtensorMap`) are specialized to exact tensor shapes without runtime stride arithmetic inside the inner loop.

### Overcoming Hopper WGMMA FP8 Accumulation Precision

As analyzed in [Low-Bit Quantization Kernels](../04-modern-frontier/18-low-bit-quantization-marlin-fp8.md), Hopper's `wgmma` FP8 Tensor Cores accumulate internally at reduced precision (~14-bit mantissa) across consecutive instructions. DeepGEMM achieves full FP32 accuracy via **two-level accumulation**:

```cpp
// Conceptual DeepGEMM inner K-loop (BLOCK_K = 128, 4x wgmma k=32 steps)
float accum_fp32[NUM_ACC_REGS] = {0.0f};

for (int k_block = 0; k_block < K / 128; ++k_block) {
    float wgmma_tmp[NUM_ACC_REGS] = {0.0f};

    // 1. Issue 4 consecutive FP8 wgmma.mma_async (4 * 32 = 128 elements)
    //    Accumulate into fresh zeroed `wgmma_tmp` registers.
    warpgroup_arrive();
    #pragma unroll
    for (int k_sub = 0; k_sub < 4; ++k_sub) {
        wgmma_m64nNk32_e4m3(smem_A[stage][k_sub], smem_B[stage][k_sub], wgmma_tmp);
    }
    warpgroup_commit_batch();
    warpgroup_wait<0>();

    // 2. Promote & apply block-wise scales on CUDA Cores once per 128 K-elements:
    //    scale_a: 1x128 per-row activation scale; scale_b: 128x128 weight block scale.
    float scale_b = load_scale_b(k_block, n_block);
    #pragma unroll
    for (int r = 0; r < NUM_ACC_REGS; ++r) {
        float scale_a = load_scale_a(row_of(r), k_block);
        accum_fp32[r] += wgmma_tmp[r] * (scale_a * scale_b);
    }
}
```

### Warp Specialization, TMA Multicast, and MoE Grouped GEMM

DeepGEMM achieves $>1{,}350\text{ TFLOP/s}$ FP8 on H800/H100 (often matching or beating cuBLASLt on non-standard LLM shapes) through three Hopper features:

1. **Warp-Specialized Persistent CTAs:** One warp group (128 threads) acts exclusively as the TMA producer, issuing `cp.async.bulk.tensor` for $A$, $B$, and `scale_a` into a ring buffer of SMEM stages while 1–2 consumer warp groups execute `wgmma` and CUDA Core FP32 promotion.
2. **TMA Multicast (`cta_group` / cluster launch):** When multiple CTAs in a 2-CTA or 4-CTA cluster share the same $A$ or $B$ tile, TMA broadcasts a single HBM read across the Distributed Shared Memory (DSMEM) of all CTAs in the cluster, cutting HBM/L2 bandwidth pressure in half for tall or skinny GEMMs.
3. **Unified MoE Grouped GEMM (`m_grouped_gemm_fp8_fp8_bf16_nt`):** For Mixture-of-Experts layers, DeepGEMM maps all experts' variable-length token groups onto a single persistent grid using a precomputed `m_indices` lookup array. Contiguous 128-row aligned expert segments are scheduled directly to CTAs without padding waste or per-expert kernel launch overhead.

> [!TIP]
> When inspecting DeepGEMM's generated SASS with `cuobjdump -sass`, verify that the `FFMA` scaling instructions from `k_block - 1` interleave directly with the `GMMA` instructions of `k_block`. If `WARPGROUP.WAIT` stalls before `FFMA`, increase the SMEM pipeline depth (`num_stages`) or split consumer warpgroups so one warpgroup executes `FFMA` while the other issues `GMMA`.
