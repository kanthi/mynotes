---
title: Inference-Serving Kernels
---

# Inference-Serving Kernels

LLM inference serving is not a single workload. A production serving engine—such as vLLM, SGLang, or TensorRT-LLM—executes two physically distinct compute regimes inside the same forward pass, often within the same CUDA stream: **prefill** (processing the prompt) and **decode** (generating one token per active request). A kernel that saturates Tensor Cores during prefill can spend 95% of its time stalled on HBM3e bandwidth or CPU launch latency during decode.

## Prefill vs. Decode: Two Incompatible Regimes

Consider an autoregressive Transformer layer with hidden dimension $d_{\text{model}}$, intermediate FFN dimension $d_{\text{ff}}$, and $N_{\text{ctx}}$ cached context tokens per request. During **prefill** of a prompt of length $S_{\text{prompt}}$ (or a chunk of $C$ tokens), every linear projection multiplies an activation matrix of shape $[C, d_{\text{model}}]$ against weights of shape $[d_{\text{model}}, d_{\text{out}}]$. When $C \ge 256$, the arithmetic intensity of the GEMM approaches the hardware ridge point, and Tensor Core throughput dominates execution time.

During **decode**, each active request contributes exactly $1$ query token per step (or $K+1$ tokens under speculative decoding). For a batch of $B$ requests:

- **Linear projections** load the entire weight matrix $W$ once per layer and multiply it by $B$ vectors. Total weight traffic is $O(d_{\text{model}} \cdot d_{\text{out}})$ bytes regardless of $B$, while FLOPs scale as $2 B d_{\text{model}} d_{\text{out}}$. Until $B$ crosses the hardware batch-size knee (analyzed in [Decode Is Memory-Bound: Measuring the Batch-Size Knee](04b-decode-batch-size-roofline.md)), linear layers are strictly HBM-bandwidth-bound.
- **Attention** cannot share KV cache reads across independent requests in the batch. Request $i$ with context length $S_i$ must stream $2 \cdot S_i \cdot d_{\text{kv}}$ elements from HBM for its own keys and values, yielding an arithmetic intensity bounded by $\approx 2$ FLOPs per loaded byte in FP16/BF16 (or $\approx 4$ in FP8). Attention decode remains memory-bandwidth-bound at *every* practical batch size.

| Phase | Dominant Bottleneck | Typical Arithmetic Intensity (BF16) | Primary Kernel Optimization |
| :--- | :--- | :--- | :--- |
| **Prefill** ($C \ge 512$) | Tensor Core compute (`mma` / `wgmma`) | $200\text{–}400$ FLOP/byte | Warp-specialized FlashAttention, persistent FP8/FP4 GEMM |
| **Decode Linear** ($B \le 64$) | HBM weight bandwidth | $1\text{–}64$ FLOP/byte | Weight-only quantization (INT4/FP4), Split-K GEMV, CUDA Graphs |
| **Decode Attention** | HBM KV-cache bandwidth | $1\text{–}4$ FLOP/byte | GQA/MLA, FP8/INT4 KV cache, [Flash-Decoding Split-KV](08-flash-decoding-split-kv.md) |
| **Sampling & Epilogues** | Launch latency & HBM round-trips | $< 1$ FLOP/byte | Sort-free top-$p$, fused RMSNorm + RoPE + KV write |

> [!IMPORTANT]
> Mixing prefill and decode in the same forward pass (**chunked prefill**) intentionally packs $C_{\text{prefill}}$ tokens alongside $B_{\text{decode}}$ decode tokens into a single ragged batch. This raises the effective batch size of every linear layer above the memory-bandwidth knee without stalling decode requests for an entire multi-second prompt prefill.

## Continuous Batching and Ragged Tensor Layouts

Static batching pads every sequence in a batch to $\max_i S_i$. If one request has $S = 4096$ and 31 requests have $S = 64$, padding wastes $98\%$ of attention FLOPs and HBM traffic. Production engines eliminate padding by packing all active tokens into a **ragged (jagged) 1D tensor** of shape $[\sum_i L_i, d]$ accompanied by a prefix-sum offset array `cu_seqlens` of shape $[B + 1]$.

For a mixed chunked-prefill batch containing $B$ sequences where sequence $i$ contributes $q_i$ query tokens ($q_i = 1$ for decode, $q_i = C_i$ for prefill) and has $k_i$ total context tokens in its KV cache:

```text
Packed Q tokens:  [ seq0 (C0 tokens) | seq1 (1 tok) | seq2 (1 tok) | seq3 (C3 tokens) ]
cu_seqlens_q:     [ 0,               C0,            C0+1,          C0+2,              C0+2+C3 ]
cu_seqlens_k:     [ 0,               K0,            K0+K1,         K0+K1+K2,          K0+K1+K2+K3 ]
```

In a ragged kernel, thread blocks cannot compute their sequence index by dividing `blockIdx.x` by a constant sequence length. Instead, the host or a lightweight metadata kernel either:

1. **Packs a tile-to-sequence lookup table** on the CPU/GPU before launch: each CTA reads `(seq_idx, q_tile_idx)` in $O(1)$ from a precomputed schedule array, enabling load-balanced scheduling across SMs.
2. **Binary-searches `cu_seqlens_q`** using `total_tokens` in $O(\log B)$ inside the CTA prologue when $B$ is small ($B \le 512$).

## Fused Decode Primitives: RMSNorm, RoPE, and KV Append

In an unfused PyTorch decode step, the sequence `RMSNorm -> QKV Linear -> Split -> RoPE -> Reshape -> KV Cache Copy` launches five separate kernels and writes intermediate activations of shape $[B, H, d_{\text{head}}]$ to HBM four times. At $B = 16$ and $d_{\text{model}} = 4096$, each HBM round-trip moves only $256\text{ KB}$, which is too small to hide kernel launch latency ($\approx 4\text{–}8\,\mu\text{s}$ per launch) and wastes DRAM bandwidth.

Fusing **RoPE (Rotary Position Embedding)** directly with **Paged KV-cache insertion** eliminates two HBM round-trips per layer. Each token $t$ computes its rotary pair $(x_{2j}, x_{2j+1}) \mapsto (x_{2j}\cos\theta_j - x_{2j+1}\sin\theta_j,\; x_{2j}\sin\theta_j + x_{2j+1}\cos\theta_j)$ in registers and writes the rotated key $K_t$ and raw value $V_t$ straight into the physical page slot `slot_mapping[t]`:

```python
import triton
import triton.language as tl

@triton.jit
def fused_rope_kv_append_kernel(
    q_ptr, k_ptr, v_ptr,            # [num_tokens, num_heads * head_dim] (packed)
    k_cache_ptr, v_cache_ptr,       # [num_blocks, block_size, num_kv_heads, head_dim]
    cos_ptr, sin_ptr,               # [max_pos, head_dim // 2]
    positions_ptr,                  # [num_tokens]
    slot_mapping_ptr,               # [num_tokens] -> physical slot = block_id * block_size + offset
    stride_q_tok, stride_k_tok, stride_v_tok,
    stride_kv_slot,
    NUM_Q_HEADS: tl.constexpr,
    NUM_KV_HEADS: tl.constexpr,
    HEAD_DIM: tl.constexpr,
    BLOCK_HEADS: tl.constexpr,
):
    tok_idx = tl.program_id(0)
    head_block = tl.program_id(1)

    pos = tl.load(positions_ptr + tok_idx)
    slot = tl.load(slot_mapping_ptr + tok_idx)
    if slot < 0:
        return  # Padding token under CUDA Graph static batching

    half_dim = HEAD_DIM // 2
    d_idx = tl.arange(0, half_dim)
    cos = tl.load(cos_ptr + pos * half_dim + d_idx).to(tl.float32)
    sin = tl.load(sin_ptr + pos * half_dim + d_idx).to(tl.float32)

    head_offsets = head_block * BLOCK_HEADS + tl.arange(0, BLOCK_HEADS)

    # Rotate Q heads in-place
    q_mask = head_offsets[:, None] < NUM_Q_HEADS
    q_base = q_ptr + tok_idx * stride_q_tok + head_offsets[:, None] * HEAD_DIM
    q0 = tl.load(q_base + d_idx[None, :], mask=q_mask, other=0.0).to(tl.float32)
    q1 = tl.load(q_base + half_dim + d_idx[None, :], mask=q_mask, other=0.0).to(tl.float32)
    tl.store(q_base + d_idx[None, :], (q0 * cos[None, :] - q1 * sin[None, :]).to(q_ptr.dtype.element_ty), mask=q_mask)
    tl.store(q_base + half_dim + d_idx[None, :], (q1 * cos[None, :] + q0 * sin[None, :]).to(q_ptr.dtype.element_ty), mask=q_mask)

    # Rotate K heads and copy V directly into paged KV cache slot
    kv_mask = head_offsets[:, None] < NUM_KV_HEADS
    k_base = k_ptr + tok_idx * stride_k_tok + head_offsets[:, None] * HEAD_DIM
    v_base = v_ptr + tok_idx * stride_v_tok + head_offsets[:, None] * HEAD_DIM
    k_dst = k_cache_ptr + slot * stride_kv_slot + head_offsets[:, None] * HEAD_DIM
    v_dst = v_cache_ptr + slot * stride_kv_slot + head_offsets[:, None] * HEAD_DIM

    k0 = tl.load(k_base + d_idx[None, :], mask=kv_mask, other=0.0).to(tl.float32)
    k1 = tl.load(k_base + half_dim + d_idx[None, :], mask=kv_mask, other=0.0).to(tl.float32)
    tl.store(k_dst + d_idx[None, :], (k0 * cos[None, :] - k1 * sin[None, :]).to(k_cache_ptr.dtype.element_ty), mask=kv_mask)
    tl.store(k_dst + half_dim + d_idx[None, :], (k1 * cos[None, :] + k0 * sin[None, :]).to(k_cache_ptr.dtype.element_ty), mask=kv_mask)

    d_full = tl.arange(0, HEAD_DIM)
    v_vals = tl.load(v_base + d_full[None, :], mask=kv_mask, other=0.0)
    tl.store(v_dst + d_full[None, :], v_vals, mask=kv_mask)
```

Notice the `if slot < 0: return` guard: when running inside a CUDA Graph with a padded static batch size, unused token slots are assigned `slot_mapping = -1` so the kernel safely skips writing into the paged KV pool. See [PagedAttention & KV Cache](07-pagedattention-kv-cache.md) for the block-table layout that generates `slot_mapping`.

## Speculative Decoding Verification and Tree Attention

Because decode is bandwidth-bound, verifying $K$ candidate draft tokens in parallel costs nearly the same wall-clock time as generating $1$ token—as long as $B \cdot (K + 1)$ remains below the batch-size knee $B^*$. Speculative decoding exploits this slack via two specialized kernel patterns:

1. **Bitmask-Packed Tree Attention**: When drafting a tree of $K$ candidate tokens (e.g., EAGLE-2/3 or Medusa), the causal mask among the $K+1$ query tokens is an arbitrary DAG rather than a lower triangle. Rather than materializing a $[K+1, K+1]$ float mask in HBM, verification kernels pack each query row's ancestor mask into a single `uint64` bitmask (for $K < 64$) passed in constant memory or registers. Inside the attention inner loop, checking causality reduces to `(tree_mask[q_local] >> k_local) & 1`.
2. **Vectorized Rejection Sampling Kernel**: Given draft probabilities $q_i(x)$ and target probabilities $p_i(x)$ for positions $i = 0, \dots, K-1$, a single kernel draws $u_i \sim \text{Uniform}(0, 1)$, accepts token $x_i$ if $u_i \le p_i(x_i) / q_i(x_i)$, and on the first rejection at index $j$ samples a bonus token from the residual distribution $\text{norm}(\max(0, p_j - q_j))$. Computing this on-device avoids synchronizing CPU and GPU between draft steps.

## Launch Overhead, CUDA Graphs, and Persistent Kernels

An 80-layer Llama-3-70B forward pass executes roughly $600\text{–}800$ individual kernels per decode step. At $5\,\mu\text{s}$ of Python + CUDA driver dispatch overhead per kernel, CPU launch latency alone consumes $3.5\text{–}4.0\text{ ms}$—often exceeding the actual GPU compute time for small batches.

Serving engines eliminate this overhead through two complementary mechanisms:

- **CUDA Graph Capture and Replay**: Capturing the entire decode step into a static graph reduces CPU dispatch to a single `cudaGraphLaunch` call ($\approx 15\,\mu\text{s}$). Because graph topology and tensor addresses are frozen at capture time, engines capture a discrete ladder of padded batch sizes (e.g., $B \in \{1, 2, 4, 8, 16, 32, 64, 128\}$) and copy dynamic metadata (`slot_mapping`, `seq_lens`, `block_tables`) into pre-allocated static device buffers before replay. For details, see [CUDA Graphs: Capture and Replay](../03-attention-and-profiling/01c-cuda-graphs-capture-replay.md).
- **Piecewise CUDA Graphs**: When a model mixes dynamic-shape prefill attention with fixed-shape linear projections (as in chunked prefill), engines split the graph around the attention operator—capturing all linear/norm/activation segments into CUDA Graphs while dispatching the ragged attention kernel eagerly.
- **Mega-Kernels and Persistent Scheduling**: Rather than launching 800 separate kernels, persistent decode engines launch a single grid of `num_sms` cooperative CTAs that loop over layers and dispatch GEMV, RMSNorm, and attention tiles via an on-device task queue, overlapping AllReduce communication with the next layer's computation.

> [!TIP]
> When profiling an inference engine with Nsight Systems (`nsys`), look for white gaps between kernels on the GPU hardware timeline. If the CUDA API thread is 100% busy in `cudaLaunchKernel` while the GPU utilization row shows 30% idle gaps, your bottleneck is CPU launch overhead rather than memory bandwidth or Tensor Core math.

## Sampling as the Final Bottleneck

Once the final hidden state $h \in \mathbb{R}^{B \times d_{\text{model}}}$ is projected through the LM head $W_{\text{lm}} \in \mathbb{R}^{d_{\text{model}} \times V}$ (where $V = 128{,}256$ for Llama 3 or $151{,}936$ for Qwen), the resulting logit tensor has $B \cdot V$ elements. Running a full radix sort for top-$k$ / top-$p$ filtering can take longer than an entire Transformer layer at small $B$. Sort-free threshold search and rejection sampling kernels—covered in [Top-k and Top-p Sampling Without a Sort](04c-top-p-sampling-sort-free.md)—resolve this final epilogue bottleneck in $O(V)$ register-resident passes.
