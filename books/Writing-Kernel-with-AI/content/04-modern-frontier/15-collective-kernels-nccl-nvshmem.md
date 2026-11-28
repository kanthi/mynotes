---
title: 'Distributed Collective Kernels: NCCL, All-to-All, and NVSHMEM'
---

# Distributed Collective Kernels: NCCL, All-to-All, and NVSHMEM

## Thesis

Once single-GPU GEMMs and attention reach 75–85% of silicon peak, multi-GPU training and inference hit a wall that no single-CTA optimization can fix: **collective communication**. In Tensor Parallelism (TP), every attention and MLP block blocks on an `AllReduce` of small hidden states; in Mixture-of-Experts Expert Parallelism (EP), every layer blocks on a data-dependent `All-to-All` token dispatch and combine. Achieving near-linear scaling requires understanding why NCCL switches between **Ring** and **Tree** topologies, when **GPU-initiated NVSHMEM** beats host-launched NCCL, and how **compute-communication overlap** hides interconnect latency inside useful Tensor Core work.

![Distributed collective kernels showing NCCL Ring vs Tree AllReduce, MoE Expert Parallel All-to-All dispatch and combine, and NVSHMEM symmetric memory overlapped with GEMM tiles.](../../images/diagram-collective-kernels-nccl-nvshmem.svg)

## Mental model

Collective performance across $N$ ranks (GPUs) with per-GPU unidirectional link bandwidth $B$ and message size $M$ is governed by two competing terms—**latency** ($\alpha$ per hop) and **bandwidth** ($\beta = 1/B$ per byte):

| Collective / Mechanism | Data Volume per Rank | Hop Count (Latency) | Best Operating Regime |
| :--- | :--- | :--- | :--- |
| **Ring AllReduce** (ReduceScatter + AllGather) | $2 \frac{N-1}{N} M$ | $2(N-1)$ | Large payloads ($M \gtrsim$ tens of MB, e.g., DDP gradient sync) |
| **Double-Binary Tree AllReduce** | $\approx 2 M$ | $2 \log_2 N$ | Small/medium payloads (TP activations, $M \sim$ KB–few MB) |
| **MoE EP All-to-All** | $\approx \frac{N-1}{N} T k H \cdot \text{bytes}$ | 1 direct hop (or 2-level NVLink + RDMA) | Expert Parallelism; latency & straggler-rank bound |
| **NVSHMEM Symmetric Heap** | Custom (fine-grained `put`/`get`/atomics) | 1 direct peer write + signal | Decode TP, dynamic MoE dispatch, fused GEMM+RS without CPU launch lag |

### NCCL protocols: `LL`, `LL128`, and `Simple`

Inside NCCL, topology (Ring vs. Tree) pairs with one of three wire protocols:

1. **`LL` (Low Latency):** Packs 4 bytes of payload + 4 bytes of synchronization flag per 8-byte atomic write (50% wire efficiency), polling directly in registers/L2 with sub-microsecond latency for tiny messages ($< 16$ KB).
2. **`LL128`:** Uses 128-byte NVLink packets carrying 120 bytes of data + an 8-byte flag (~94% wire efficiency), delivering both low latency and high NVLink bandwidth for medium TP payloads.
3. **`Simple`:** Separates bulk DMA/copy from a memory-fence flag, reaching ~98% bandwidth efficiency for huge buffers at the cost of higher synchronization latency.

## Worked examples

### 1. Modeling Ring vs. Tree AllReduce crossover

For $N$ GPUs, a Ring AllReduce splits $M$ into $N$ chunks and executes $N-1$ steps of ReduceScatter followed by $N-1$ steps of AllGather:

$$T_{\text{ring}}(M, N) = 2(N-1)\alpha + 2\frac{N-1}{N}\frac{M}{B}$$

A Tree AllReduce reduces up a binary tree and broadcasts down, cutting latency from $O(N)$ to $O(\log_2 N)$ hops:

$$T_{\text{tree}}(M, N) = 2(\log_2 N)\alpha_{\text{tree}} + 2\frac{M}{B_{\text{tree}}}$$

Run this analytical crossover script (pure Python, CPU runnable) to see why TP decode payloads ($M \le 1$ MB) strongly favor Tree or custom NVSHMEM one-shot AllReduce, while gradient AllReduce ($M = 256$ MB) favors Ring.

```python
# collective_cost_model.py — Ring vs. Tree vs. One-Shot AllReduce latency/bandwidth crossover
import math


def ring_time_us(bytes_m: int, n_ranks: int, hop_us: float = 1.8, bw_gbs: float = 400.0) -> float:
    latency = 2 * (n_ranks - 1) * hop_us
    bw_us = (2 * (n_ranks - 1) / n_ranks) * bytes_m / (bw_gbs * 1e3)  # GB/s * 1e3 = bytes/us
    return latency + bw_us


def tree_time_us(bytes_m: int, n_ranks: int, hop_us: float = 2.0, bw_gbs: float = 360.0) -> float:
    hops = 2 * math.ceil(math.log2(max(n_ranks, 2)))
    latency = hops * hop_us
    bw_us = 2 * bytes_m / (bw_gbs * 1e3)
    return latency + bw_us


def oneshot_nvlink_us(bytes_m: int, n_ranks: int, hop_us: float = 1.2, bw_gbs: float = 450.0) -> float:
    """Every rank reads/pushes directly to all peers in 1 step; trades N*M traffic for O(1) hops."""
    return hop_us + (n_ranks - 1) * bytes_m / (bw_gbs * 1e3)


if __name__ == "__main__":
    N = 8  # e.g., 8x H100 NVSwitch node
    print(f"{'Payload':>10} | {'Ring (us)':>10} | {'Tree (us)':>10} | {'OneShot (us)':>12} | Fastest")
    print("-" * 64)
    for kb in (4, 32, 256, 2048, 16384, 131072):
        m = kb * 1024
        r = ring_time_us(m, N)
        t = tree_time_us(m, N)
        o = oneshot_nvlink_us(m, N)
        best = min((r, "Ring"), (t, "Tree"), (o, "OneShot"))[1]
        print(f"{kb:7d} KB | {r:10.2f} | {t:10.2f} | {o:12.2f} | {best}")
```

This explains why production serving stacks (vLLM, SGLang, TensorRT-LLM) replace NCCL `AllReduce` during small-batch decode with a **custom one-shot / two-shot NVLink peer-memory kernel**: at 32 KB, avoiding 14 ring hops saves >20 µs *per transformer layer*—milliseconds per token!

### 2. MoE Expert Parallelism All-to-All (and hierarchical NVLink + RDMA)

In [Mixture-of-Experts Kernels](09-moe-routing-and-grouped-gemm.md), once tokens route to top-$k$ experts hosted across $N_{\text{EP}}$ GPUs, every layer executes:

1. **Metadata exchange:** Each rank computes `send_counts[peer]` via a local histogram and exchanges counts (`AllToAll` of small `int32` vectors).
2. **Quantize + Dispatch (`All-to-All`):** Quantize hidden states to FP8/INT8 *before* network transfer (halving network bytes immediately!) and route tokens to the rank owning each expert.
3. **Grouped GEMM:** Run local expert FFNs (see [Mixture-of-Experts Kernels](09-moe-routing-and-grouped-gemm.md)).
4. **Combine (`All-to-All`):** Send expert outputs back to the originating rank and reduce with router weights $w_{t,j}$.

Across multiple nodes (e.g., 8 GPUs/node over NVLink, connected across nodes via InfiniBand/RoCE), **naive flat `ncclAllToAll`** sends duplicate copies of a token over slow inter-node RDMA whenever multiple selected experts live on the same remote node. **Hierarchical dispatch** (used by DeepSeek's **DeepEP**) sends each token over RDMA **at most once per remote node**, then fans it out across intra-node NVLink—cutting inter-node traffic by up to $k\times$.

### 3. GPU-initiated communication with NVSHMEM (CUDA pattern)

Standard NCCL collectives are **stream-ordered, CPU-initiated**: if a persistent MoE kernel or warp-specialized GEMM produces one tile at a time, waiting for the entire matrix to finish before launching `ncclReduceScatter` prevents overlap and incurs 5–15 µs of CUDA launch + proxy latency.

**NVSHMEM** allocates a **symmetric heap** across all PEs (Processing Elements = GPUs) so device threads inside a CUDA kernel can issue non-blocking one-sided `put` / `get` + atomic signal increments directly into remote GPU HBM:

```cuda
// nvshmem_tile_push.cu — Conceptual GPU-initiated tile producer + NVSHMEM put-with-signal
// Requires NVSHMEM + CUDA toolkit + NVLink/IB cluster to compile and run.
#include <nvshmem.h>
#include <nvshmemx.h>

__global__ void gemm_epilogue_push_tile(
    const half* __restrict__ local_tile,
    half* __restrict__ remote_sym_buf,     // Allocated via nvshmem_malloc()
    uint64_t* __restrict__ signal_flags,   // Symmetric signal array on peer
    int tile_idx,
    int tile_elems,
    int target_pe
) {
    // 1. Wait until this CTA finishes computing local_tile in SMEM/registers
    __syncthreads();

    // 2. Leader thread or warp issues non-blocking RMA put + atomic signal to target PE
    if (threadIdx.x == 0) {
        size_t offset = static_cast<size_t>(tile_idx) * tile_elems;
        nvshmemx_putmem_nbi_warp(
            remote_sym_buf + offset,
            local_tile,
            tile_elems * sizeof(half),
            target_pe
        );
        // Ensure put is ordered before incrementing the peer's arrival counter
        nvshmem_fence();
        nvshmemx_signal_op(signal_flags + tile_idx, 1ULL, NVSHMEM_SIGNAL_ADD, target_pe);
    }
}

__global__ void consumer_wait_tile(
    const uint64_t* __restrict__ signal_flags,
    int tile_idx
) {
    if (threadIdx.x == 0) {
        // Spin cleanly until remote producer increments signal_flags[tile_idx] == 1
        nvshmem_uint64_wait_until(
            const_cast<uint64_t*>(signal_flags + tile_idx),
            NVSHMEM_CMP_EQ,
            1ULL
        );
    }
    __syncthreads();
    // Safe to consume remote_sym_buf[tile_idx] immediately
}
```

> [!WARNING]
> **Always place `nvshmem_fence()` before signaling—and match symmetric allocation shapes**
>
> One-sided `putmem_nbi` writes can reorder on NVLink/NIC fabric relative to a subsequent `signal_op`. Without `nvshmem_fence()` between data payload and flag increment, the peer GPU can observe the flag and read stale HBM data. Furthermore, `nvshmem_malloc` must be called identically (same byte size, same order) on all PEs.

### 4. Compute-communication overlap patterns

Two practical ways to overlap communication with compute in PyTorch/CUDA without rewriting the entire network stack:

1. **Tile-chunked stream overlap (coarse-grained):** Split an `M`-row GEMM + `AllGather`/`ReduceScatter` into $C$ chunks (e.g., $C = 4$). While chunk $k$ runs its GEMM on compute stream `S0`, chunk $k-1$ runs `ncclReduceScatter` on high-priority comm stream `S1`, synchronized by lightweight `cudaEvent`s.
2. **Dual-batch / micro-batch ping-pong (DeepSeek-V3 style):** Split a training/prefill batch into two independent micro-batches (`A` and `B`). While micro-batch `A` is blocked inside MoE `All-to-All` dispatch/combine on the network, the SMs execute attention + shared-expert GEMMs for micro-batch `B`—hiding communication almost completely without SM-contention bugs.

## Trap

**Running `AllReduce` on a high-priority NCCL stream while GEMMs consume 100% of SMs—starving NCCL's communication CTAs.**

NCCL kernels are still GPU kernels: they need SMs (typically 4–32 CTAs depending on `NCCL_MAX_CTAS`) to drive copy engines and reductions. If a persistent GEMM kernel occupies every SM on the GPU until completion, a "parallel" NCCL stream sits queued behind the GEMM with **zero overlap**. Fixes:

- Reserve SMs explicitly via `cudaLaunchAttributePriority` / green contexts / `sm_margin` (so NCCL CTAs preempt or run in dedicated SMs), **or**
- Use **NVLink hardware multicast (`nvls` / `TMA` multicast)** or **Copy Engine (`ce`) / RDMA GPUDirect Async** paths that move bytes without burning SM compute cycles.

## Boring rule

Measure **isolated compute time ($T_{\text{comp}}$)**, **isolated collective time ($T_{\text{comm}}$)**, and **overlapped step time ($T_{\text{overlap}}$)** on Nsight Systems (`nsys`):

- If $T_{\text{overlap}} \approx T_{\text{comp}} + T_{\text{comm}}$, you have a hidden stream sync, allocator lock, or SM starvation—not overlap.
- Use **Ring** for large buffers, **Tree** or **one-shot peer-memory** for small TP latency, and **NVSHMEM / DeepEP** when dynamic MoE routing or tile-level pipelining eliminates host-launch bubbles.

## Try this

1. Run `collective_cost_model.py` and vary `n_ranks` from `8` (single NVSwitch node) to `64` (multi-node RDMA, `bw_gbs=50.0`, `hop_us=4.0`) to find the exact Ring vs. Tree crossover payload.
2. On a multi-GPU node, capture an `nsys` trace with `NCCL_DEBUG=INFO` and inspect whether NCCL chose `Ring` or `Tree` and `LL`, `LL128`, or `Simple` for your model's hidden dimension.
3. Sketch a 2-micro-batch ping-pong schedule for an MoE transformer layer showing where `All-to-All dispatch`, `Attention`, `GroupedGEMM`, and `All-to-All combine` overlap.

## Sources

- [NVIDIA NCCL Documentation & Topology Selection](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/index.html)
- [NVIDIA NVSHMEM Programming Guide](https://docs.nvidia.com/nvshmem/api/index.html)
- [DeepSeek-V3 Technical Report (DualPipe & FP8 All-to-All Overlap)](https://arxiv.org/abs/2412.19437)
- [DeepEP: Efficient Expert-Parallelism Communication Library](https://github.com/deepseek-ai/DeepEP)
