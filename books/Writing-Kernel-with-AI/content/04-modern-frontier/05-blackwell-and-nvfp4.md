---
title: Blackwell & NVFP4
---

# Blackwell & NVFP4

NVIDIA's Blackwell architecture (SM100 on B200 and GB200) breaks from Hopper's register-accumulated `wgmma` execution model. Where Hopper required a 128-thread warpgroup to hold Tensor Core accumulators in the general-purpose register file (RF), Blackwell introduces a dedicated 256 KB per-SM **Tensor Memory (TMEM)**, single-thread **`tcgen05.mma`** instructions (UMMA), 2-SM cooperative CTA pairs, and native hardware support for **NVFP4** block-scaled 4-bit floating-point arithmetic.

![NVIDIA Blackwell B200 architecture showing NVFP4 16-element E2M1 micro-blocks with E4M3 scales flowing via TMA into SMEM, executed by single-thread tcgen05.mma into dedicated 256 KB Tensor Memory TMEM.](../../images/diagram-blackwell-tmem-nvfp4.svg)

## SM100 Architectural Shift: From Hopper WGMMA to Blackwell UMMA

On Hopper (SM90), a single FP32 accumulator tile of shape $128 \times 256$ required $32{,}768$ 32-bit registers across a 128-thread warpgroup—consuming half of the SM's 64K-register file and leaving little room for double-buffered epilogues or concurrent FlashAttention softmax state. Blackwell eliminates this register pressure by decoupling Tensor Core accumulation from the register file:

| Feature | Hopper (SM90, H100) | Blackwell (SM100, B200) |
| :--- | :--- | :--- |
| **MMA Instruction** | `wgmma.mma_async` (warpgroup-level) | `tcgen05.mma` (UMMA, **single-thread** issued) |
| **Issuing Threads** | All 128 threads in a warpgroup | **1 elected thread** (`elect.sync`) per CTA or 2-CTA pair |
| **Accumulator Storage** | General-purpose Register File (RMEM) | Dedicated **256 KB Tensor Memory (TMEM)** |
| **Operand A Source** | SMEM or RMEM | SMEM or TMEM (enables back-to-back GEMMs like Attention) |
| **Operand B Source** | SMEM only | SMEM only |
| **Multi-SM Cooperation** | TMA multicast across cluster CTAs | **2-SM MMA** (`cta_group::2`): 2 CTAs in a cluster execute one $256 \times N$ MMA |
| **Native 4-bit Math** | None (software dequantize to FP8/BF16) | **NVFP4** & **MXFP4** hardware block-scaled `tcgen05.mma` |

Because `tcgen05.mma` is issued by a single elected thread, the remaining threads in the CTA are freed from MMA orchestration and can run warp-specialized TMA loads or TMEM-to-GMEM epilogues asynchronously. Furthermore, in **2-SM mode** (`cta_group::2`), a pair of CTAs in a 2-CTA cluster cooperates on a single $256 \times N \times K$ MMA instruction: CTA 0 supplies the top 128 rows of $A$, CTA 1 supplies the bottom 128 rows of $A$, and both multicast/share $B$, cutting SMEM bandwidth for $B$ in half.

## Tensor Memory (TMEM): 256 KB Dedicated Accumulator SRAM

Every SM100 multiprocessor contains **256 KB of Tensor Memory (TMEM)** organized as a 2D array of **128 lanes (rows) $\times$ 512 columns**, where each cell is 32 bits wide ($128 \times 512 \times 4\text{ bytes} = 262{,}144\text{ bytes}$).

TMEM is explicitly managed by the kernel rather than implicitly allocated by the compiler:

1. **Allocation (`tcgen05.alloc`)**: A single warp allocates a contiguous range of columns (in multiples of 32 columns, up to 512) and receives a 32-bit TMEM base address (`taddr`) stored in shared memory.
2. **Accumulation (`tcgen05.mma`)**: The elected MMA-issuer thread streams tiles from SMEM into `taddr`. In Attention kernels (such as FlashAttention-4), the output of $S = QK^\top$ sits in TMEM, gets softmax-rescaled, and can be read *directly* from TMEM as Operand A for $O = PV$ without staging $P$ through SMEM.
3. **Epilogue Readback (`tcgen05.ld`)**: Epilogue warps explicitly load finished FP32/FP16 accumulators from TMEM into registers (`tcgen05.ld.sync.aligned.32x32b.xN`) using lane-aligned warp access patterns (each warp of 32 threads accesses a 32-lane slice of the 128 lanes), apply bias/activation, and store to GMEM via TMA store or vectorized `STG`.
4. **Deallocation (`tcgen05.dealloc`)**: Must be called by the owning warp before the CTA exits, or subsequent CTAs scheduled on that SM will deadlock waiting for TMEM capacity.

> [!CAUTION]
> TMEM access is **lane-restricted**: warps 0–3 map to TMEM lanes $0\text{–}31$, $32\text{–}63$, $64\text{–}95$, and $96\text{–}127$ respectively (e.g., via `32x32b` data movement shapes). Attempting to read lanes outside a warp's assigned 32-lane bank or forgetting `tcgen05.dealloc` results in hardware illegal-instruction faults or hangs.

## NVFP4 Format: Dual-Level Micro-Scaling

Standard 4-bit floating-point (**E2M1**: 1 sign bit, 2 exponent bits with bias $1$, 1 mantissa bit) has only 16 bit patterns representing 15 distinct values (plus $-0$):

$$
\text{E2M1 values} = \{0,\; \pm 0.5,\; \pm 1.0,\; \pm 1.5,\; \pm 2.0,\; \pm 3.0,\; \pm 4.0,\; \pm 6.0\}
$$

With a maximum representable magnitude of $6.0$ and only a 2-bit exponent, E2M1 cannot represent a raw tensor without severe underflow/overflow. The Open Compute Project **MXFP4** standard addresses this with a 32-element block sharing an 8-bit **E8M0** power-of-two scale ($2^{e-127}$).

**NVFP4** (NVIDIA's Blackwell 4-bit format) tightens both the block size and the scale precision using a **dual-level scaling** scheme:

- **Micro-block size**: **16 contiguous elements** along the $K$ (contraction) dimension share one unsigned 8-bit **UE4M3** scale factor $s_b$ (no sign bit, 4 exponent bits, 3 mantissa bits, max value $448.0$).
- **Global tensor scale**: A single FP32 scalar $S_{\text{global}}$ per tensor maps the tensor's global dynamic range into the representable range of $(\text{UE4M3} \times \text{E2M1})$.

For a 16-element block $x_{b, 0:15}$ inside tensor $X$:

$$
S_{\text{global}} = \frac{\max_{i} |x_i|}{6.0 \times 448.0}, \qquad s_b = \text{round}_{\text{UE4M3}}\!\left(\frac{\max_{j \in b} |x_j|}{6.0 \cdot S_{\text{global}}}\right)
$$

$$
q_{b, j} = \text{round}_{\text{E2M1}}\!\left(\frac{x_{b, j}}{S_{\text{global}} \cdot s_b}\right), \qquad \hat{x}_{b, j} = S_{\text{global}} \cdot s_b \cdot q_{b, j}
$$

Notice the storage overhead: 16 E2M1 elements occupy $8$ bytes, and 1 UE4M3 scale occupies $1$ byte, giving an effective size of $\frac{8 + 1}{16} = \mathbf{0.5625\text{ bytes/element}}$ ($4.5\text{ bits/element}$), compared to $4.25\text{ bits/element}$ for MXFP4 ($1$ byte per 32 elements).

## Quantization Error Analysis: NVFP4 vs. MXFP4

Why spend $0.25$ extra bits per element on smaller blocks and UE4M3 scales? Because **E8M0 power-of-two scales waste up to $50\%$ of the E2M1 dynamic range**.

Consider a 16-element vector $x$ whose maximum magnitude is $m = 6.5$:
- **Under MXFP4 (E8M0 scale)**: The ideal scale is $6.5 / 6.0 = 1.083$. Since E8M0 can only represent powers of two ($\dots, 0.5, 1.0, 2.0, \dots$), it must round *up* to $s_{\text{E8M0}} = 2.0$ to avoid clipping $6.5$ (which would exceed $1.0 \times 6.0 = 6.0$). Every element in the block is now divided by $2.0$: the maximum representable value is $2.0 \times 6.0 = 12.0$, leaving $[6.5, 12.0]$ completely unused and halving the effective resolution of all smaller elements in the block!
- **Under NVFP4 (UE4M3 scale, assuming $S_{\text{global}} = 1.0$)**: UE4M3 has 3 mantissa bits, so around $1.0$ its step size is $2^{-3} = 0.125$. It rounds $1.083$ up to $s_{\text{UE4M3}} = 1.125$. The block's ceiling is $1.125 \times 6.0 = 6.75$, wasting less than $4\%$ of the dynamic range and preserving nearly a full extra bit of precision across all 16 elements.

In addition, halving the block size from $32$ to $16$ isolates outliers to half as many neighboring weights/activations, which is critical when quantizing LLM activations alongside weights (W4A4).

## TMA Block-Scale Loading and `tcgen05.mma.kind::mxf4nvf4`

In a Blackwell NVFP4 GEMM, dequantization does **not** happen in CUDA cores or registers. The `tcgen05.mma.kind::mxf4nvf4.block_scale.scale_vec::4X` instruction natively consumes:
- Packed FP4 tiles $A$ and $B$ from SMEM (two E2M1 values per byte).
- Packed UE4M3 scale-factor tiles $\text{SFA}$ and $\text{SFB}$ from SMEM (or TMEM), laid out in a hardware-swizzled block-scale layout (`SfKMajor` / `128x4` atom) so each $K=64$ MMA step reads 4 scale factors per row/column (`scale_vec::4X`, since $64 / 16 = 4$ micro-blocks).

Inside the Tensor Core, each 16-element micro-block dot product is scaled by $s_{A, b} \cdot s_{B, b}$ and accumulated in FP32 inside TMEM. The single global scale product $S_{\text{global}, A} \cdot S_{\text{global}, B}$ is applied once in the FP32 epilogue when reading accumulators out of TMEM—delivering up to $9\text{ PFLOP/s}$ dense ($18\text{ PFLOP/s}$ sparse) on a single B200 GPU.
