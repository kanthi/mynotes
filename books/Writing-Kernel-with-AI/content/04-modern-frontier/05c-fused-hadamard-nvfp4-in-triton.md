---
title: A Fused Hadamard + NVFP4 Quantization Kernel in Triton
---

# A Fused Hadamard + NVFP4 Quantization Kernel in Triton

Quantizing activations or weights directly to 4-bit floating point (NVFP4) fails catastrophically in the presence of channel-wise outliers. Because NVFP4 allocates a shared 8-bit unsigned scale (`UE4M3`) per 16-element micro-block, a single outlier of magnitude $M$ forces the remaining 15 values in that block to be quantized against a grid spacing of $M / 6$, crushing small signals to zero. Applying an orthogonal Walsh-Hadamard Transform (WHT) before quantization spreads outlier energy uniformly across the block, reducing the $\ell_\infty$ crest factor by up to $\sqrt{k}$ without changing the $\ell_2$ norm or the inner product of transformed tensors.

Running the Hadamard transform and NVFP4 quantization as two separate kernels wastes more than half of available HBM bandwidth by writing and re-reading intermediate BF16 tensors. Fusing the Rademacher sign flip, Fast Walsh-Hadamard Transform (FWHT), micro-block `amax` reduction, `UE4M3` scale computation, and E2M1 nibble packing into a single Triton kernel cuts global memory traffic by $2.56\times$ and keeps all intermediate states in registers.

## Bandwidth Bottleneck of Unfused Quantization

Consider quantizing an activation tensor $X \in \mathbb{R}^{M \times K}$ stored in BF16 (2 bytes/element) to NVFP4. As detailed in [Blackwell and NVFP4](05-blackwell-and-nvfp4.md), NVFP4 packs two 4-bit E2M1 values per byte ($0.5$ bytes/element) alongside one 8-bit `UE4M3` scale factor per 16 elements ($1/16 = 0.0625$ bytes/element), totaling $0.5625$ bytes/element for the quantized output.

In an **unfused** two-kernel pipeline:
1. **Kernel 1 (WHT)**: Reads $X$ in BF16 ($2$ B/elem) and writes $Y = \tilde{H}_k X$ in BF16 ($2$ B/elem).
2. **Kernel 2 (NVFP4 Quantize)**: Reads $Y$ in BF16 ($2$ B/elem) and writes packed E2M1 + `UE4M3` scales ($0.5625$ B/elem).

Total global memory traffic is $2 + 2 + 2 + 0.5625 = 6.5625$ bytes/element. In a **fused** kernel, $X$ is read once ($2$ B/elem), transformed and quantized entirely in SRAM/registers, and written out once ($0.5625$ B/elem), totaling $2.5625$ bytes/element:

$$\text{Traffic Reduction} = \frac{6.5625}{2.5625} = 2.56\times$$

For a typical LLM linear layer input of shape $(8192, 4096)$ ($N = 3.355 \times 10^7$ elements), the unfused pipeline moves $220.2\text{ MB}$ across HBM, whereas the fused kernel moves $86.0\text{ MB}$. On an HBM3e GPU with $8\text{ TB/s}$ peak bandwidth, this shifts the lower-bound execution time from $27.5\ \mu\text{s}$ down to $10.7\ \mu\text{s}$ while eliminating a kernel launch.

## Mathematical Foundations of the Hadamard Transform

### Orthogonality and Outlier Redistribution

The unnormalized Sylvester Hadamard matrix $H_k \in \{-1, +1\}^{k \times k}$ for $k = 2^m$ is defined recursively:

$$H_1 = [1], \qquad H_{2k} = \begin{bmatrix} H_k & H_k \\ H_k & -H_k \end{bmatrix}$$

Its normalized form $\tilde{H}_k = \frac{1}{\sqrt{k}} H_k$ is symmetric and orthogonal: $\tilde{H}_k^T \tilde{H}_k = I_k$. Consequently, transforming both operands of a matrix multiplication preserves exact inner products:

$$(\tilde{H}_k x)^T (\tilde{H}_k w) = x^T \tilde{H}_k^T \tilde{H}_k w = x^T w$$

For a vector $x \in \mathbb{R}^k$ containing a single spike of magnitude $c$ and $k - 1$ small entries of magnitude $\epsilon \ll c$, the original $\ell_\infty$ norm is $c$. After applying $\tilde{H}_k$, every output coordinate $y_j = \frac{1}{\sqrt{k}} \sum_{i=0}^{k-1} (H_k)_{ji} x_i$ satisfies:

$$|y_j| \le \frac{1}{\sqrt{k}} \|x\|_1 \approx \frac{c + (k-1)\epsilon}{\sqrt{k}}$$

For $k = 16$, a single outlier shrinks by a factor of $4\times$; for $k = 64$, it shrinks by $8\times$.

### Rademacher Randomization and Block Size Coupling

If a vector happens to align with a row of $H_k$ (for instance, alternating $+c, -c, +c, -c$), its transform $\tilde{H}_k x$ concentrates all energy into a single output coordinate, recreating the outlier. Multiplying $x$ elementwise by a fixed pseudo-random Rademacher sign vector $s \in \{-1, +1\}^k$ breaks coherent alignment:

$$y = \tilde{H}_k \operatorname{diag}(s) x$$

> [!NOTE]
> Because $\operatorname{diag}(s)^2 = I_k$, the combined Randomized Hadamard Transform (RHT) matrix $R_k = \tilde{H}_k \operatorname{diag}(s)$ remains strictly orthogonal ($R_k^T R_k = I_k$). In practice, $s$ can be generated deterministically from a seed in registers using Philox or bit-hashed column indices, requiring zero extra HBM reads.

Choosing $k$ involves a trade-off between outlier suppression and register/tile complexity:
- **$k = 16$**: Matches NVFP4's micro-block size of 16 elements exactly. Every 16-element group is both a Hadamard block and a quantization block, requiring zero cross-warp communication.
- **$k = 64$ or $k = 128$**: Suppresses outliers by $8\times$ to $11.3\times$, spanning 4 or 8 consecutive NVFP4 micro-blocks per Hadamard block.

### Butterfly FWHT vs. Register Matrix Multiply

The Fast Walsh-Hadamard Transform computes $H_k x$ in $k \log_2 k$ additions/subtractions without multiplications. At stage $d \in \{0, \dots, m-1\}$ with stride $2^d$, pairs $(i, i \oplus 2^d)$ update as:

$$x'_i = x_i + x_{i \oplus 2^d}, \qquad x'_{i \oplus 2^d} = x_i - x_{i \oplus 2^d}$$

In Triton, where intra-register cross-lane indexing is constrained by the block layout, we have two clean options:
1. **Tensor Core / `tl.dot` formulation**: Reshape a tile of `[BLOCK_M, BLOCK_K]` into `[BLOCK_M * (BLOCK_K // k), k]` and multiply by a constant `[k, k]` matrix $\tilde{H}_k$ in BF16/FP16 via `tl.dot`. For $k = 16$ or $k = 64$, this maps directly to MMA instructions at peak Tensor Core throughput.
2. **Reshaped Butterfly in Triton**: Reshape `[BLOCK_M, BLOCK_K]` into `[BLOCK_M, BLOCK_K // k, 2, 2, ...]` and apply $\log_2 k$ vectorized `+` and `-` stages along axis pairs, avoiding any Tensor Core precision loss.

For $k = 16$, a 4-stage reshaped butterfly executes only $4 \times 16 = 64$ FP32 additions per 16-element vector in registers, keeping full FP32 precision prior to quantization.

## NVFP4 Two-Level Microscaling and E2M1 Packing

NVFP4 represents a tensor $Y$ using a global FP32 tensor scale $S_{\text{global}}$, per-16-element `UE4M3` block scales $s_{\text{blk}}$, and 4-bit `E2M1` quantized elements $q$:

$$Y_{b, i} \approx S_{\text{global}} \cdot s_{\text{blk}, b} \cdot q_{b, i}$$

The `E2M1` format (1 sign bit, 2 exponent bits with bias $1$, 1 mantissa bit) encodes the 8 non-negative magnitudes:

$$\{0,\ 0.5,\ 1.0,\ 1.5,\ 2.0,\ 3.0,\ 4.0,\ 6.0\}$$

with maximum representable magnitude $M_{\text{fp4}} = 6.0$. The unsigned `UE4M3` block scale (4 exponent bits with bias $7$, 3 mantissa bits, no sign bit) has maximum finite value $M_{\text{e4m3}} = 448.0$. Given the global tensor maximum $\text{amax}_{\text{tensor}} = \max |Y|$, the scales are computed as:

$$S_{\text{global}} = \frac{\text{amax}_{\text{tensor}}}{6.0 \times 448.0}, \qquad s_{\text{blk}, b} = \operatorname{quant}_{\text{UE4M3}}\!\left(\frac{\max_{i \in b} |Y_{b,i}|}{6.0 \cdot S_{\text{global}}}\right)$$

Each element is then scaled by $(S_{\text{global}} \cdot s_{\text{blk}, b})^{-1}$, clamped to $[-6.0, 6.0]$, and rounded to the nearest `E2M1` code (ties to even). Two consecutive `E2M1` nibbles $(q_{2j}, q_{2j+1})$ are packed into one `uint8` byte as `(q_{2j+1} << 4) | q_{2j}`.

### Concrete Numerical Walkthrough ($k = 16$)

Suppose a 16-element BF16 vector contains one severe outlier:

$$x = [12.0,\ 0.2,\ -0.1,\ 0.3,\ 0.0,\ -0.2,\ 0.1,\ 0.2,\ -0.3,\ 0.1,\ 0.0,\ -0.1,\ 0.2,\ -0.2,\ 0.1,\ 0.0]$$

- **Without Hadamard**: $\text{amax} = 12.0$. With $S_{\text{global}} = 1.0$, $s_{\text{blk}} = 2.0$, so the effective step size near zero is $2.0 \times 0.5 = 1.0$. Every entry $0.1, 0.2, 0.3$ falls below $0.5$ (half of the smallest non-zero grid point $1.0$) and rounds to $0.0$—15 out of 16 elements are wiped out!
- **With $\tilde{H}_{16}$**: Using $R_{16} = \tilde{H}_{16} \operatorname{diag}(s)$ with $s = \mathbf{1}$, the first coordinate $12.0$ contributes $\pm 12.0 / 4 = \pm 3.0$ across all 16 positions. The transformed vector has $\max |y_i| \approx 3.125$, reducing the crest factor by $3.84\times$. Now $s_{\text{blk}} \approx 0.5208$ (nearest `UE4M3` value $0.53125$), and the smallest `E2M1` step drops to $0.53125 \times 0.5 \approx 0.266$, preserving the fine structure across all 16 elements after inverse transformation.

## Complete Fused Triton Kernel Implementation

The kernel below fuses a Rademacher sign flip, a 4-stage FP32 Walsh-Hadamard butterfly ($k = 16$), micro-block `amax` reduction, `UE4M3` scale encoding, and `E2M1` nibble packing. On Blackwell (SM100+), the `E2M1` conversion can also be emitted via inline PTX `cvt.rn.satfinite.e2m1x2.f32`; the portable bitwise helper below works across both Hopper and Blackwell while matching IEEE round-to-nearest-even semantics.

```python
import torch
import triton
import triton.language as tl


@triton.jit
def _fwht_16_fp32(x):
    """Exact 4-stage butterfly FWHT on shape [..., 16] in FP32."""
    # Stage 1: stride 8 -> reshape [..., 2, 8]
    N: tl.constexpr = x.shape[0]
    G: tl.constexpr = x.shape[1]
    t = tl.reshape(x, [N, G, 2, 8])
    a, b = tl.split(tl.permute(t, [0, 1, 3, 2]))  # [N, G, 8] each
    t = tl.permute(tl.join(a + b, a - b), [0, 1, 3, 2])

    # Stage 2: stride 4 -> reshape [N, G, 4, 2, 2]
    t = tl.reshape(t, [N, G, 2, 2, 4])
    a, b = tl.split(tl.permute(t, [0, 1, 2, 4, 3]))
    t = tl.permute(tl.join(a + b, a - b), [0, 1, 2, 4, 3])

    # Stage 3: stride 2
    t = tl.reshape(t, [N, G, 4, 2, 2])
    a, b = tl.split(tl.permute(t, [0, 1, 2, 4, 3]))
    t = tl.permute(tl.join(a + b, a - b), [0, 1, 2, 4, 3])

    # Stage 4: stride 1
    t = tl.reshape(t, [N, G, 8, 2])
    a, b = tl.split(t)
    t = tl.join(a + b, a - b)

    return tl.reshape(t, [N, G, 16]) * 0.25  # 1 / sqrt(16) = 0.25


@triton.jit
def _quantize_e2m1_nibble(val):
    """Round FP32 values to 4-bit E2M1 codes (uint8 in [0, 15])."""
    sign = tl.where(val < 0.0, 8, 0).to(tl.uint8)
    av = tl.minimum(tl.abs(val), 6.0)
    # Midpoints between {0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0}
    # Ties-to-even at exact midpoints: 0.25->0, 0.75->1.0, 1.25->1.0, 1.75->2.0, 2.5->2.0, 3.5->4.0, 5.0->4.0
    code = tl.zeros_like(sign)
    code = tl.where(av > 0.25, 1, code)
    code = tl.where(av >= 0.75, 2, code)
    code = tl.where(av > 1.25, 3, code)
    code = tl.where(av >= 1.75, 4, code)
    code = tl.where(av > 2.50, 5, code)
    code = tl.where(av >= 3.50, 6, code)
    code = tl.where(av > 5.00, 7, code)
    return sign | code


@triton.autotune(
    configs=[
        triton.Config({"BLOCK_M": 64, "BLOCK_K": 128}, num_warps=4, num_stages=2),
        triton.Config({"BLOCK_M": 128, "BLOCK_K": 128}, num_warps=8, num_stages=2),
        triton.Config({"BLOCK_M": 64, "BLOCK_K": 256}, num_warps=8, num_stages=3),
    ],
    key=["M", "K"],
)
@triton.jit
def fused_hadamard_nvfp4_kernel(
    X_ptr,
    Q_ptr,
    Scale_ptr,
    global_scale_ptr,
    M,
    K,
    stride_xm,
    stride_qm,
    stride_sm,
    seed: tl.constexpr,
    BLOCK_M: tl.constexpr,
    BLOCK_K: tl.constexpr,
):
    pid_m = tl.program_id(0)
    pid_k = tl.program_id(1)

    offs_m = pid_m * BLOCK_M + tl.arange(0, BLOCK_M)
    offs_k = pid_k * BLOCK_K + tl.arange(0, BLOCK_K)
    mask = (offs_m[:, None] < M) & (offs_k[None, :] < K)

    # 1. Coalesced BF16 load -> FP32
    x = tl.load(X_ptr + offs_m[:, None] * stride_xm + offs_k[None, :], mask=mask, other=0.0).to(tl.float32)

    # 2. Deterministic Rademacher sign flip (+1 / -1) in registers
    k_mod16 = offs_k % 16
    rand_bits = tl.randint(seed, k_mod16)
    rademacher = tl.where((rand_bits & 1) == 0, 1.0, -1.0)
    x = x * rademacher[None, :]

    # 3. Reshape into 16-element blocks and apply FWHT
    NUM_GROUPS: tl.constexpr = BLOCK_K // 16
    x_blk = tl.reshape(x, [BLOCK_M, NUM_GROUPS, 16])
    y_blk = _fwht_16_fp32(x_blk)

    # 4. Micro-block amax and UE4M3 scale computation
    global_scale = tl.load(global_scale_ptr)
    blk_amax = tl.max(tl.abs(y_blk), axis=2)  # [BLOCK_M, NUM_GROUPS]
    raw_scale = blk_amax / (6.0 * global_scale)

    # Cast to FP8 E4M3 (positive values map identically to UE4M3 in [0, 448])
    blk_scale_fp8 = tl.clamp(raw_scale, 0.0, 448.0).to(tl.float8e4nv)
    blk_scale_f32 = blk_scale_fp8.to(tl.float32)

    # Guard against division by zero for all-zero blocks
    inv_scale = tl.where(blk_scale_f32 > 0.0, 1.0 / (blk_scale_f32 * global_scale), 0.0)
    y_norm = y_blk * inv_scale[:, :, None]

    # 5. Quantize to E2M1 and pack pairs along the last axis
    y_pairs = tl.reshape(y_norm, [BLOCK_M, NUM_GROUPS * 8, 2])
    lo_f32, hi_f32 = tl.split(y_pairs)
    lo_q = _quantize_e2m1_nibble(lo_f32)
    hi_q = _quantize_e2m1_nibble(hi_f32)
    packed = (hi_q << 4) | lo_q  # [BLOCK_M, BLOCK_K // 2] uint8

    # 6. Coalesced stores for packed FP4 bytes and UE4M3 block scales
    offs_q = pid_k * (BLOCK_K // 2) + tl.arange(0, BLOCK_K // 2)
    q_mask = (offs_m[:, None] < M) & (offs_q[None, :] < (K // 2))
    tl.store(Q_ptr + offs_m[:, None] * stride_qm + offs_q[None, :], packed, mask=q_mask)

    offs_s = pid_k * NUM_GROUPS + tl.arange(0, NUM_GROUPS)
    s_mask = (offs_m[:, None] < M) & (offs_s[None, :] < (K // 16))
    tl.store(Scale_ptr + offs_m[:, None] * stride_sm + offs_s[None, :], blk_scale_fp8, mask=s_mask)
```

> [!TIP]
> On SM100 (Blackwell), replace `_quantize_e2m1_nibble` with `tl.inline_asm_elementwise("cvt.rn.satfinite.e2m1x2.f32 $0, $1, $2;", "=r,f,f", [hi_f32, lo_f32], dtype=tl.uint32, is_pure=True, pack=1)` to emit a single hardware `cvt.rn.satfinite.e2m1x2.f32` instruction per pair of elements, eliminating all branchless `tl.where` comparisons.

## Profiling and Register Pressure Considerations

Because the fused kernel executes purely in registers without shared-memory staging for the Hadamard butterfly, watch two metrics in Nsight Compute:

1. **Achieved DRAM / HBM Bandwidth**: With `BLOCK_K = 128` or `256` and `BLOCK_M = 64` or `128`, each thread block processes $64 \times 128 = 8192$ BF16 elements ($16\text{ KB}$ input) and writes $4\text{ KB}$ of packed FP4 plus $512\text{ B}$ of scales. The compiler generates vectorized `LDG.E.128` loads and `STG.E.64`/`STG.E.128` stores, saturating HBM read/write ports above 85% of peak bandwidth.
2. **Register Spill Check (`Local Memory Overhead`)**: The `tl.reshape` + `tl.permute` + `tl.split` sequence for `_fwht_16_fp32` holds 16 elements per logical row in registers. Keeping `BLOCK_M * BLOCK_K <= 16384` with `num_warps=8` limits per-thread register usage below 64 registers/thread, maintaining high occupancy to hide HBM latency.

If you need $k = 64$ Hadamard blocks instead of $k = 16$ for stronger outlier suppression, keep the same kernel structure and replace `_fwht_16_fp32` with a $64 \times 64$ BF16 `tl.dot` against a constant normalized Hadamard matrix `H_64` in registers, then reshape `[BLOCK_M, BLOCK_K // 16, 16]` for the NVFP4 micro-block `amax` and packing stages.
