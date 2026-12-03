---
title: 'Distributed Collective Kernels: NCCL, All-to-All, and NVSHMEM'
---
# Distributed Collective Kernels: NCCL, All-to-All, and NVSHMEM

![Distributed collective kernels showing NCCL Ring vs Tree AllReduce, MoE Expert Parallel All-to-All dispatch and combine, and NVSHMEM symmetric memory overlapped with GEMM tiles](../../images/diagram-collective-kernels-nccl-nvshmem.svg)

Single-GPU kernel optimization hits a hard physical wall once model weights, KV caches, or activation tensors exceed one device's HBM capacity or compute budget. Scaling across $P$ GPUs introduces inter-GPU communication whose latency and bandwidth overhead frequently dominates step time unless communication primitives are engineered with the same rigor as compute kernels.

## Analytical Cost Models for Collectives

Collective communication time is governed by the $\alpha$–$\beta$–$\gamma$ model:

$$T_{\text{comm}}(M) = \alpha \cdot S + \frac{M_{\text{step}}}{\beta} + \gamma \cdot M_{\text{red}}$$

where $\alpha$ is per-message synchronization and fabric latency, $S$ is the number of sequential communication steps, $M_{\text{step}}$ is the total bytes transferred per rank across those steps, $\beta$ is unidirectional link bandwidth per rank, and $\gamma$ is the per-byte reduction compute cost.

To compare collective algorithms fairly across GPU counts $P$, we distinguish **algorithmic bandwidth** ($B_{\text{alg}}$) from **bus bandwidth** ($B_{\text{bus}}$). For an AllReduce of a tensor of size $M$ bytes completed in time $T$:

$$B_{\text{alg}} = \frac{M}{T}, \qquad B_{\text{bus}} = \frac{2(P - 1)}{P} \cdot B_{\text{alg}}$$

The factor $\frac{2(P - 1)}{P}$ reflects the information-theoretic minimum bytes each rank must send and receive in a ReduceScatter followed by an AllGather when no in-network switch reduction is used.

> [!NOTE]
> With NVLink Switch (NVLS) hardware multicast and in-switch reduction on Hopper/Blackwell NVSwitch fabrics (`multimem.ld_reduce`), each rank sends $M$ bytes once to the switch and receives $M$ bytes once back. The bus-bandwidth factor drops from $\frac{2(P-1)}{P}$ to $2$ independent of $P$, effectively doubling peak AllReduce throughput for large tensors.

## NCCL Ring, Tree, and NVLS AllReduce

NCCL selects among Ring, Double Binary Tree, and NVLS protocols based on tensor size $M$, rank count $P$, and topology.

| Algorithm | Steps ($S$) | Bytes Sent per Rank | Latency Term | Best Regime |
| :--- | :--- | :--- | :--- | :--- |
| **Ring AllReduce** | $2(P - 1)$ | $2 \frac{P - 1}{P} M$ | $O(P \alpha)$ | Large $M$, small-to-medium $P$ |
| **Double Binary Tree** | $2 \log_2 P$ | $2 M$ (pipelined) | $O(\alpha \log_2 P)$ | Small-to-medium $M$, large $P$ |
| **NVLS (Multimem)** | $2$ (hardware) | $M$ (via multicast) | $O(\alpha)$ | NVSwitch-connected GPUs (H100/B200) |

In a **Ring AllReduce** across $P = 8$ H100 GPUs connected via 450 GB/s unidirectional NVLink 4.0 ($\beta = 450\text{ GB/s}$), a $M = 128\text{ MB}$ gradient tensor is split into $P = 8$ chunks of $16\text{ MB}$ each. Over $2(P-1) = 14$ steps, each rank transmits $14 \times 16\text{ MB} = 224\text{ MB}$. Neglecting latency $\alpha$, the transfer time is:

$$T_{\text{ring}} \approx \frac{224\text{ MB}}{450\text{ GB/s}} \approx 0.498\text{ ms} \implies B_{\text{alg}} \approx 257\text{ GB/s}, \quad B_{\text{bus}} \approx 450\text{ GB/s}$$

For a tiny $M = 64\text{ KB}$ tensor at $P = 64$ GPUs over InfiniBand ($\alpha \approx 2\,\mu\text{s}$), Ring requires $126$ sequential steps ($252\,\mu\text{s}$ in latency alone), whereas a Tree AllReduce needs only $2 \log_2(64) = 12$ steps ($24\,\mu\text{s}$).

### NCCL Protocols: LL, LL128, and Simple

Inside the GPU, NCCL kernels use three synchronization protocols that trade bandwidth efficiency for synchronization latency:

1. **LL (Low Latency):** Packs 4 bytes of data alongside a 4-byte monotonic flag into an 8-byte atomic write. Receivers spin on the flag without separate barrier messages. Maximum payload efficiency is $50\%$, ideal for $M < 256\text{ KB}$.
2. **LL128:** Uses 128-byte cache-line writes consisting of 120 bytes of payload and an 8-byte flag, achieving $93.75\%$ ($15/16$) bandwidth efficiency while retaining inline flag polling. Requires hardware support for 128-byte atomic stores across NVLink.
3. **Simple:** Transfers large contiguous buffers via `cudaMemcpy` or direct SM copy/reduction loops, synchronized by separate head/tail FIFO pointers in mapped memory. Achieves near-100% link utilization for $M > 1\text{ MB}$ but incurs higher handshake latency.

> [!WARNING]
> Standard NCCL kernels occupy Streaming Multiprocessors (SMs) to execute copies and reductions (`NCCL_MAX_CTAS`). Running an AllReduce concurrently on a second CUDA stream steals SMs from compute kernels, causing wave quantization and L2 cache thrashing unless SM counts are explicitly partitioned or Copy Engines (CE) / TMA-based symmetric memory are used.

## MoE Expert Parallelism: All-to-All Dispatch and Combine

Mixture-of-Experts (MoE) models distribute $E$ experts across $P_{\text{EP}}$ ranks. Given a batch of $B$ tokens with top-$k$ routing, each rank holds $B$ tokens and dispatches each token's hidden state $h \in \mathbb{R}^{H}$ to the rank owning its target expert(s), runs grouped GEMMs (see [MoE Routing and Grouped GEMM](09-moe-routing-and-grouped-gemm.md)), and performs a second All-to-All (**Combine**) to sum expert outputs weighted by router gates back to the originating rank.

Unlike AllReduce, **All-to-All** has no in-network reduction during dispatch and exhibits severe **dynamic load imbalance**:
- Total bytes sent by rank $r$ is $M_r = \sum_{e \notin \text{local}(r)} n_{r \to e} \cdot H \cdot \text{sizeof}(\text{dtype})$, where $n_{r \to e}$ varies every forward pass.
- Under standard `ncclAllToAll` (implemented as $P_{\text{EP}}$ point-to-point `ncclSend`/`ncclRecv` pairs), the host CPU must know exact receive counts `recv_splits` before launching the collective, forcing a **GPU-to-CPU synchronization** (`cudaMemcpy` of token counts) right on the critical path.

### High-Throughput vs. Low-Latency MoE Dispatch

Modern 2025–2026 MoE communication kernels (such as DeepEP) eliminate host synchronization by writing token counts and payloads directly from GPU threads using symmetric memory and **InfiniBand GPUDirect Async (IBGDA)**:

- **Prefill (High-Throughput):** Large token counts ($B \ge 1024$) saturate NVLink within a node and RDMA across nodes. Kernels use two-stage hierarchical routing: NVLink gathers/scatters within the node, and RDMA transfers coalesced inter-node buffers.
- **Decode (Low-Latency):** Small batches ($B \in [1, 128]$) are strictly latency-bound. Each token is sent directly from the GPU SM to the remote GPU's RDMA NIC queue pair via MMIO doorbell writes (IBGDA), bypassing the CPU proxy thread entirely and cutting per-token dispatch+combine latency from $\sim 150\,\mu\text{s}$ down to $\sim 20\text{--}40\,\mu\text{s}$.

## NVSHMEM and Fine-Grained Compute-Communication Overlap

To hide communication behind compute, coarse-grained stream overlap (launching NCCL on stream $S_1$ while GEMM runs on stream $S_2$) fails when:
1. A single GEMM saturates all SMs, starving the NCCL kernel.
2. Fine-grained dependencies exist inside a single layer (e.g., Row-Parallel Linear + AllReduce, or Column-Parallel AllGather + GEMM).

**NVSHMEM** exposes a Partitioned Global Address Space (PGAS) over NVLink and RDMA. Every rank allocates a **symmetric heap** (`nvshmem_malloc`) at identical virtual addresses (or via uniform offset handles), enabling any GPU thread or warp to issue non-blocking `nvshmem_putmem_nbi`, `nvshmem_getmem_nbi`, or direct load/store (`nvshmem_ptr`) instructions to peer GPUs without host intervention.

### Overlapping GEMM Epilogues with Symmetric Memory Puts

Consider a distributed **GEMM + ReduceScatter** (or **AllGather + GEMM**) fused into a single persistent kernel. Instead of waiting for the entire $(M, N)$ matrix multiply to finish before calling `ncclReduceScatter`, each Thread Block (CTA) writes its finished output tile $(B_M, B_N)$ directly into the destination rank's symmetric buffer as soon as the tile's $K$-loop completes, then increments a remote monotonic signal counter:

```cpp
#include <cuda_bf16.h>
#include <nvshmem.h>
#include <nvshmemx.h>

// Fused persistent GEMM epilogue + asynchronous NVSHMEM tile scatter.
// Each CTA computes one (BM, BN) output tile destined for `target_pe`.
__global__ void gemm_epilogue_nvshmem_put(
    const __nv_bfloat16* __restrict__ local_tile_out,
    __nv_bfloat16* __restrict__ sym_dst_buf,
    uint64_t* __restrict__ sym_signal,
    int target_pe,
    int tile_elems,
    int tile_offset_elems)
{
    const int tid = threadIdx.x;
    const int my_pe = nvshmem_my_pe();

    // 1. Write local tile result to symmetric staging or directly to peer PE.
    //    For intra-node NVLink, nvshmem_ptr returns a direct peer VA.
    __nv_bfloat16* remote_ptr =
        static_cast<__nv_bfloat16*>(nvshmem_ptr(sym_dst_buf, target_pe));

    if (remote_ptr != nullptr) {
        // Direct NVLink vectorized store (16 bytes = 8 bf16 per thread)
        const int vec_elems = tile_elems / 8;
        const uint4* src_v = reinterpret_cast<const uint4*>(local_tile_out);
        uint4* dst_v = reinterpret_cast<uint4*>(remote_ptr + tile_offset_elems);
        for (int i = tid; i < vec_elems; i += blockDim.x) {
            dst_v[i] = src_v[i];
        }
    } else {
        // Inter-node fallback: warp-cooperative non-blocking RDMA put
        if (tid < 32) {
            nvshmemx_putmem_nbi_warp(
                sym_dst_buf + tile_offset_elems,
                local_tile_out,
                tile_elems * sizeof(__nv_bfloat16),
                target_pe);
        }
    }

    // 2. Ensure all tile stores are visible at system scope before signaling.
    __syncthreads();
    if (tid == 0) {
        if (remote_ptr != nullptr) {
            __threadfence_system();
            // Atomic release signal on remote peer's symmetric memory
            uint64_t* remote_sig =
                static_cast<uint64_t*>(nvshmem_ptr(sym_signal, target_pe));
            atomicAdd_system(reinterpret_cast<unsigned long long*>(remote_sig), 1ULL);
        } else {
            nvshmem_quiet();
            nvshmemx_signal_op(sym_signal, 1ULL, NVSHMEM_SIGNAL_ADD, target_pe);
        }
    }
}
```

Two hardware memory-ordering details in this kernel are critical for correctness:
1. **`__threadfence_system()`** (not `__threadfence()`): Plain `__threadfence()` orders writes only to the local GPU's L2 cache. Peer GPUs reading over NVLink or PCIe require system-scope ordering so that data writes become visible before the signal increment.
2. **`nvshmem_quiet()` before `nvshmemx_signal_op`:** On RDMA paths, `putmem_nbi` is non-blocking and may be reordered relative to subsequent operations unless `nvshmem_quiet()` ensures remote NIC completion before the signal is sent.

### Tile-Level AllGather + GEMM Consumer Synchronization

In the inverse pattern (**AllGather + GEMM**), a consumer CTA needs $K$-tiles from all $P$ ranks. Rather than gathering the entire activation matrix up front, the kernel orders its $K$-loop to consume **local tiles first** while remote tiles arrive asynchronously via `nvshmem_putmem_nbi` or Copy Engine `cuMemcpyAsync`:

```python
# PyTorch SymmetricMemory (2.5+) pattern for intra-node NVLink AllGather+GEMM
import torch
import torch.distributed as dist
import torch.distributed._symmetric_memory as symm_mem

def setup_symmetric_buffer(shape: tuple[int, ...], dtype: torch.dtype, group: dist.ProcessGroup):
    # Allocates NVLink-accessible multicast/peer-mapped tensor
    tensor = symm_mem.empty(shape, dtype=dtype, device="cuda")
    hdl = symm_mem.rendezvous(tensor, group=group)
    return tensor, hdl
```

By polling `sym_signal[peer_pe]` only right before consuming `peer_pe`'s slice of $K$, the first $\frac{1}{P}$ of the GEMM executes with zero communication stall, and the remaining $\frac{P-1}{P}$ overlaps with NVLink transfers.

> [!TIP]
> When profiling overlapped collective kernels in Nsight Systems, verify that NVLink TX/RX utilization counters overlap directly with Tensor Core (`SM Active`) execution bars. If Tensor Core activity drops to zero during the epilogue, the CTA count allocated to communication is either too high (starving compute) or too low (failing to saturate the NVLink ports).
