---
title: Flash Attention 4
---

# Flash Attention 4

FlashAttention-3 exploited Hopper's asynchronous `WGMMA` and TMA pipelines to overlap softmax with matrix multiplication, reaching ~75% of H100's BF16 Tensor Core peak. Moving to NVIDIA Blackwell (SM100 / B200) breaks that balance. While Blackwell more than doubles BF16 Tensor Core throughput (from ~989 TFLOP/s on H100 to ~2,250 TFLOP/s on B200), the Special Function Units (SFUs) that execute hardware `exp2` (`MUFU.EX2`) do not scale at the same rate. Left unmodified, an attention kernel on Blackwell spends more time stalled on SFU exponentiation than executing matrix multiplications.

FlashAttention-4 (FA4) redesigns the attention algorithm and warp schedule around Blackwell's asymmetric compute-to-SFU ratio and new hardware primitives: Tensor Memory (`TMEM`), `tcgen05.mma`, 2-CTA cooperative MMA, FMA-emulated `exp2` polynomials, conditional softmax rescaling, and asymmetric ping-pong warp-group execution.

## Asymmetric Scaling on Blackwell and the `exp2` Bottleneck

Consider a standard attention tile of size $B_r \times B_c = 128 \times 128$ with head dimension $d = 128$. Processing one $K, V$ tile requires:
- $QK^T$: $2 B_r B_c d = 2 \times 128^3 = 4{,}194{,}304$ Tensor Core FLOPs.
- $PV$: $2 B_r B_c d = 2 \times 128^3 = 4{,}194{,}304$ Tensor Core FLOPs.
- Softmax exponentiation: $B_r B_c = 16{,}384$ `exp2` operations.

The ratio of Tensor Core FLOPs to `exp2` evaluations is:

$$\frac{4 B_r B_c d}{B_r B_c} = 4d = 512\text{ Tensor Core FLOPs per }\texttt{exp2}$$

Compare the hardware execution rates per SM on H100 versus B200:

| Hardware Unit | H100 (SM90) | B200 (SM100) | Scaling Factor |
| :--- | :--- | :--- | :--- |
| BF16 Tensor Core | 4,096 FLOPs/cycle | 8,192–16,384 FLOPs/cycle (2-CTA) | $2\times$–$4\times$ |
| FP32 FMA (`FFMA`) | 128 FLOPs/cycle | 128–256 FLOPs/cycle | $1\times$–$2\times$ |
| SFU (`MUFU.EX2`) | 16 ops/cycle | 16–32 ops/cycle | $\approx 1\times$–$2\times$ |

On B200, computing $4{,}194{,}304$ BF16 FLOPs at 8,192 FLOPs/cycle takes $512$ cycles for $QK^T$ and $512$ cycles for $PV$. Meanwhile, issuing $16{,}384$ `MUFU.EX2` instructions at 16 ops/cycle takes $1{,}024$ cycles—matching or exceeding the entire $QK^T + PV$ MMA time, before even counting online softmax reductions, rescaling, and register-to-TMEM transfers.

> [!IMPORTANT]
> On Blackwell, `exp2` is no longer a minor epilogue inside the softmax loop; it is a co-primary throughput bottleneck alongside Tensor Cores. Offloading `exp2` from the saturated SFU to the underutilized FP32 FMA pipeline is essential to keep Tensor Cores fed.

## Tensor Memory (`TMEM`) and `tcgen05.mma`

In Hopper (see [FlashAttention from Scratch: FA1 to FA3](01-flashattention-from-scratch-fa1-to-fa3.md)), `WGMMA` accumulators live in the general-purpose register file (`RMEM`), forcing a painful trade-off: large $B_r \times B_c$ tiles consume up to 255 registers per thread, restricting occupancy to a single consumer warp group or causing register spills.

Blackwell introduces **Tensor Memory (`TMEM`)**, a dedicated 256 KB per-SM on-chip memory bank (512 columns $\times$ 128 lanes $\times$ 32 bits) separate from both Shared Memory (228 KB) and the Register File (256 KB). The 5th-generation Tensor Core instruction `tcgen05.mma` reads operands from SMEM (or TMEM for $P$ in $PV$) and writes accumulators directly into TMEM:

1. **Zero Register Pressure for Accumulators**: The $S = QK^T$ and $O = PV$ accumulators reside in TMEM, freeing general-purpose registers for softmax math and address generation.
2. **Asynchronous Issue from a Single Warp**: Unlike Hopper's `WGMMA` (which requires all 128 threads of a warp group to participate), `tcgen05.mma` is issued by a single thread in a single MMA warp, leaving the remaining warps free to execute softmax and epilogue work concurrently.
3. **2-CTA Cooperative MMA (`cta_group::2`)**: Two neighboring CTAs in a cluster cooperate on a single large $256 \times 128$ MMA tile. Each CTA loads only half of $K$ and $V$ via TMA multicast across DSMEM, doubling the effective Tensor Core throughput per tile while halving per-CTA SMEM bandwidth.

## Software-Emulated `exp2` via FMA Polynomials

To bypass the SFU bottleneck, FA4 evaluates $2^x$ on the FP32 FMA (`FFMA`) pipeline using range reduction and a minimax polynomial approximation.

### Range Reduction and IEEE-754 Bit Injection

Decompose any input $x \in \mathbb{R}$ (after clamping $x \ge -126$ to avoid subnormals) into an integer part $n$ and a fractional remainder $f$:

$$n = \lfloor x \rceil = \operatorname{round}(x), \qquad f = x - n \in [-0.5,\ 0.5]$$

Then:

$$2^x = 2^n \cdot 2^f$$

Because $f \in [-0.5, 0.5]$, $2^f$ is smooth and well-approximated by a degree-3 minimax polynomial $P_3(f) = c_0 + c_1 f + c_2 f^2 + c_3 f^3$ generated via the Remez algorithm:

$$P_3(f) = 1.0000000 + 0.6931472 f + 0.2402265 f^2 + 0.0555041 f^3$$

Over $f \in [-0.5, 0.5]$, the maximum relative error of $P_3(f)$ is bounded by:

$$\max_{f \in [-0.5, 0.5]} \frac{|P_3(f) - 2^f|}{2^f} \approx 2.1 \times 10^{-4}$$

This is more than $35\times$ tighter than BF16's machine epsilon ($2^{-7} \approx 7.81 \times 10^{-3}$). Adding a fourth-degree term ($c_4 f^4$) drops the relative error below $1.1 \times 10^{-5}$, matching FP16 precision.

Multiplying by $2^n$ requires zero floating-point multiplications: in IEEE-754 single precision, adding $n$ to the biased exponent field of $P_3(f) \in [0.707, 1.414]$ (whose exponent bits are $126$ or $127$) is simply an integer addition `((n << 23) + float_as_int(P_3(f)))`!

### Concrete Numerical Example

Evaluate $2^{-1.35}$ using the degree-3 FMA polynomial (exact value: $2^{-1.35} = 0.3922921$):
1. Range reduction: $n = \operatorname{round}(-1.35) = -1$, $f = -1.35 - (-1) = -0.35$.
2. Horner's method in FMA:
   - $t_1 = c_3 f + c_2 = 0.0555041(-0.35) + 0.2402265 = 0.2208001$
   - $t_2 = t_1 f + c_1 = 0.2208001(-0.35) + 0.6931472 = 0.6158672$
   - $P_3(f) = t_2 f + c_0 = 0.6158672(-0.35) + 1.0 = 0.7844465$
3. Exponent bit-injection: `float_as_int(0.7844465) = 0x3F48D158`. Adding $(-1) \times 2^{23} = -\text{0x00800000}$ yields `0x3EC8D158`, which decodes in IEEE-754 FP32 to $0.3922232$—a relative error of $1.75 \times 10^{-4}$.

### Hybrid SFU + FMA Dispatch

In CUDA/PTX, the compiler lowers `round` (`rintf`) and 3–4 `fma.rn.f32` instructions plus `add.s32` in ~6–7 cycles per element on the FMA pipe. Rather than abandoning the SFU completely, FA4 splits the workload: a fraction of tiles (or warps) uses `MUFU.EX2` while the majority uses FMA-emulated `exp2`, saturating both execution pipes simultaneously.

```cuda
__device__ __forceinline__ float fast_exp2_fma(float x) {
    // Clamp to avoid underflow into denormals or exponent wrap
    x = fmaxf(x, -126.0f);
    float n = rintf(x);
    float f = x - n;

    // Degree-3 minimax polynomial for 2^f on [-0.5, 0.5]
    float p = fmaf(0.0555041f, f, 0.2402265f);
    p = fmaf(p, f, 0.6931472f);
    p = fmaf(p, f, 1.0000000f);

    // Inject integer exponent 2^n directly into IEEE-754 exponent bits
    int bits = __float_as_int(p) + (static_cast<int>(n) << 23);
    return __int_as_float(bits);
}
```

## Conditional Online Softmax Rescaling

In standard FlashAttention, every $K, V$ step computes the new row maximum $m_{\text{new}} = \max(m_{\text{old}}, m_{\text{tile}})$ and rescales the running output accumulator $O \leftarrow O \cdot 2^{m_{\text{old}} - m_{\text{new}}}$ before accumulating $P V$. On Blackwell, $O$ lives in TMEM; rescaling $O$ requires reading $O$ from TMEM into registers (`tcgen05.ld`), multiplying by $\alpha = 2^{m_{\text{old}} - m_{\text{new}}}$, and writing $O$ back to TMEM (`tcgen05.st`) before `tcgen05.mma` can accumulate $PV$.

When $m_{\text{new}} = m_{\text{old}}$ (which happens in 60%–85% of $K, V$ iterations once the dominant attention sink or local window peak has been seen), $\alpha = 1.0$, making the TMEM round-trip completely redundant. FA4 introduces **conditional rescaling**:
- Maintain a threshold $\tau$ (e.g., $\tau = 0$ for exact arithmetic, or a small $\tau$ such as $\tau = 8.0$ in $\log_2$ space where rescaling is deferred by adjusting the row-sum normalizer until a larger jump occurs).
- Whenever $m_{\text{new}} - m_{\text{old}} \le \tau$, the softmax warp skips `tcgen05.ld`/`tcgen05.st` on $O$ entirely, keeping $m_{\text{old}}$ as the reference maximum and adjusting the exponent argument $S_{ij} - m_{\text{old}}$ directly.

## Asymmetric Ping-Pong Warp-Group Scheduling

Because `tcgen05.mma` executes asynchronously and writes to TMEM, FA4 organizes each CTA into specialized warp roles synchronized by `mbarrier` objects in shared memory:

1. **Producer Warp (1 warp)**: Issues TMA asynchronous bulk tensor loads for $K_j, V_j$ into circular SMEM ring buffers.
2. **MMA Warp (1 warp)**: Issues `tcgen05.mma` for $S_0 = Q_0 K_j^T$ into TMEM buffer 0, then $S_1 = Q_1 K_j^T$ into TMEM buffer 1, interleaved with $O_0 \mathrel{+}= P_0 V_j$ and $O_1 \mathrel{+}= P_1 V_j$.
3. **Two Consumer Warp-Groups (8 warps total, 4 per group)**: Ping-pong between tile $Q_0$ and $Q_1$. While Consumer Group 0 reads $S_0$ from TMEM, runs FMA `exp2`, and writes $P_0$ back to SMEM/TMEM, the MMA warp is already computing $S_1$ and $O_0$ on the Tensor Cores.

```text
Cycle Timeline (Steady State):
Producer Warp : [TMA K_j+1, V_j+1] -------------------------------------------->
MMA Warp      : [QK0_j] [PV1_j-1] [QK1_j] [PV0_j] [QK0_j+1] [PV1_j] ...
Consumer WG 0 :         [--- Softmax S0_j ---]            [--- Softmax S0_j+1 ---]
Consumer WG 1 : [Softmax S1_j-1]         [--- Softmax S1_j ---]
```

This ping-pong overlap hides both TMEM load/store latency and the FMA `exp2` latency behind Tensor Core MMA execution, pushing Blackwell forward attention utilization past 1,500–1,600 TFLOP/s in BF16 and enabling deterministic, contention-free backward passes via 2-CTA `dK`/`dV` reduction.
