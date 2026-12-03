---
title: 'TurboQuant: Rotate-then-Quantize KV Caches at 3 Bits'
---

# TurboQuant: Rotate-then-Quantize KV Caches at 3 Bits

Standard per-token or per-channel INT4/INT3 quantization breaks down on transformer KV caches because specific key and value channels exhibit persistent activation outliers ($10\times\text{–}50\times$ larger than the median coordinate). Under uniform scalar quantization, a single outlier stretches the step size $\Delta = (\max - \min) / (2^b - 1)$ across all coordinates in the group, causing catastrophic quantization error at $b = 3$ bits.

**TurboQuant** eliminates outlier sensitivity and calibration overhead in one step: apply a **data-oblivious random orthogonal rotation** to each vector before scalar quantization, then optionally allocate 1 bit to a **Quantized Johnson-Lindenstrauss (QJL)** residual sketch to make inner products mathematically unbiased.

## Mathematical Foundation: Concentration on the Sphere

Let $x \in \mathbb{R}^d$ be any key or value vector with Euclidean norm $r = \|x\|_2$, and let $\Pi \in O(d)$ be a random orthogonal matrix (or a randomized Fast Walsh-Hadamard Transform $\Pi = \frac{1}{\sqrt{d}} H_d D$, where $H_d$ is the $d \times d$ Hadamard matrix and $D = \text{diag}(\pm 1)$ has i.i.d. Rademacher signs).

Because $\Pi$ is orthogonal, norms and inner products are strictly preserved:

$$\|\Pi x\|_2 = \|x\|_2, \qquad \langle \Pi q,\, \Pi k \rangle = \langle q,\, k \rangle$$

Crucially, for any fixed unit vector $u = x / \|x\|_2 \in S^{d-1}$, the rotated coordinates $y = \Pi u$ are distributed uniformly on the unit hypersphere. Each coordinate $y_i$ follows a Beta-like marginal distribution whose density converges rapidly to a centered Gaussian as $d$ grows:

$$y_i \xrightarrow{d \to \infty} \mathcal{N}\!\left(0,\, \frac{1}{d}\right)$$

Even at $d = 128$, any outlier energy in $x$ is spread evenly across all $128$ coordinates of $y$. No per-channel scales, zero-points, or calibration datasets are required.

### Stage 1: Optimal Scalar Lloyd-Max Quantization

Because the rotated unit vector $y = \Pi x / \|x\|_2$ has a known, fixed marginal distribution $f(y) \approx \mathcal{N}(0, 1/d)$, we can precompute the **exact** MSE-optimal $b$-bit scalar quantizer (Lloyd-Max centroids $\{c_0, \dots, c_{2^b - 1}\}$ and midpoints) offline once for a given $(d, b)$ and hardcode the tiny lookup table directly in GPU registers.

For $d = 128$ and $b = 3$ ($8$ centroids), the standardized Gaussian Lloyd-Max centroids $\tilde{c}$ (scaled by $1/\sqrt{d}$ at runtime) are symmetric around zero:

$$\tilde{c} \approx \{\pm 0.245,\; \pm 0.756,\; \pm 1.344,\; \pm 2.152\}$$

Scalar Gaussian Lloyd-Max quantization achieves distortion $D_{\text{mse}}(b) \approx \frac{\sqrt{3}\pi}{2} \cdot 4^{-b}$ per unit-norm vector—within a small constant factor of the Shannon rate-distortion lower bound $4^{-b}$. At $b = 3$, this gives $\text{MSE} \approx 0.034$ per unit vector, compared to $> 0.40$ when an unrotated $10\times$ channel outlier saturates INT3.

### Stage 2: Unbiased Inner-Product Correction with QJL (TurboQuant$_{\text{prod}}$)

While Lloyd-Max minimizes reconstruction MSE, any deterministic scalar quantizer introduces a small negative norm bias ($\mathbb{E}[\|\hat{y}\|_2^2] < \|y\|_2^2$) and slight inner-product bias on high-magnitude attention logits $q^\top k$, which distorts softmax probabilities.

**TurboQuant$_{\text{prod}}$** fixes this at the same $b$-bit total budget by splitting the bits:
1. Quantize $y$ with a $(b-1)$-bit Lloyd-Max quantizer $Q_{b-1}(y)$ (e.g., $2$ bits = $4$ centroids for a $3$-bit total budget).
2. Compute the residual $r = y - Q_{b-1}(y)$.
3. Apply a **1-bit QJL transform** using an independent random Rademacher/Gaussian projection $S \in \mathbb{R}^{d \times d}$:

$$z = \text{sign}(S r) \in \{-1, +1\}^d, \qquad \hat{r} = \sqrt{\frac{\pi}{2}} \frac{\|r\|_2}{d} S^\top z$$

By Grothendieck's identity, $\mathbb{E}[\text{sign}(\langle s, r \rangle) \langle s, q \rangle] = \sqrt{\frac{2}{\pi}} \frac{\langle q, r \rangle}{\|r\|_2}$ for $s \sim \mathcal{N}(0, I_d)$. Therefore:

$$\mathbb{E}\big[\langle q,\, Q_{b-1}(y) + \hat{r} \rangle\big] = \langle q,\, Q_{b-1}(y) \rangle + \langle q,\, r \rangle = \langle q,\, y \rangle$$

The inner product estimator is **strictly unbiased**, with variance bounded by $O\!\left(\frac{\|q\|_2^2 \|r\|_2^2}{d}\right)$, where $\|r\|_2^2$ is already shrunk by the $(b-1)$-bit Lloyd-Max first stage.

## Memory Footprint at 3 Bits ($d_h = 128$)

Consider storing one key vector of dimension $d_h = 128$ in TurboQuant at $b = 3$ bits:

| Component | Bit / Byte Cost | Notes |
| :--- | :--- | :--- |
| $128 \times 3$-bit codes | $384\text{ bits} = 48\text{ bytes}$ | Packed into `12` `uint32` words or `6` `uint64` words |
| Vector norm $\|x\|_2$ | $16\text{ bits} = 2\text{ bytes}$ | FP16 scale per vector |
| **Total per vector** | **$50\text{ bytes}$** | **$3.125$ effective bits/dim ($5.12\times$ vs. FP16)** |

For TurboQuant$_{\text{prod}}$ at $3$ bits ($2$-bit Lloyd-Max + $1$-bit QJL): $256\text{ bits}$ (codes) $+ 128\text{ bits}$ (QJL signs) $+ 16\text{ bits}$ ($\|x\|_2$) $+ 16\text{ bits}$ ($\|r\|_2$) $= 52\text{ bytes}$ ($3.25$ bits/dim, $4.92\times$ compression).

> [!IMPORTANT]
> **Query-Side Rotation Amortization**: Because $\langle q, k \rangle = \langle \Pi q, \Pi k \rangle$, the decode kernel rotates the single query vector $q$ by $\Pi$ **once** before entering the KV loop. Inside the loop over $N$ keys, the kernel only unpacks 3-bit indices, performs an 8-entry register LUT lookup, and takes the dot product directly in the rotated domain—never running an inverse Hadamard transform per key!

## GPU Kernel: Fused FWHT and 3-Bit LUT Dequantization

Using the Fast Walsh-Hadamard Transform $\Pi x = \frac{1}{\sqrt{d}} H_d (D \odot x)$ reduces rotation complexity from $O(d^2)$ to $O(d \log_2 d)$ ($7$ butterfly stages for $d = 128$). In Triton, the butterfly stages run entirely in registers via `tl.reshape` and elementwise add/sub, and 3-bit codes packed $8$ per `uint32` (using $24$ bits per `uint32` or $32$ values across $3$ `uint32` words) are unpacked with bitmasks and shifts.

The following Triton snippet shows the query-side FWHT rotation and 3-bit LUT dequantization inside a decode attention inner loop:

```python
import triton
import triton.language as tl


@triton.jit
def _fwht_128(x, signs):
    """In-register 128-point randomized Walsh-Hadamard transform: (H_128 @ (signs * x)) / sqrt(128)."""
    x = x * signs
    # 7 butterfly stages for d = 128
    for stage in tl.static_range(7):
        stride = 1 << stage
        pairs = 128 // (2 * stride)
        xr = tl.reshape(x, [pairs, 2, stride])
        a = xr[:, 0, :]
        b = xr[:, 1, :]
        out = tl.join(a + b, a - b)  # [pairs, stride, 2] -> permute/reshape
        x = tl.reshape(tl.trans(out, (0, 2, 1)), [128])
    return x * (1.0 / 11.313708498984761)  # 1 / sqrt(128)


@triton.jit
def _dequant_3bit_lut(packed_u8, norms, lut_ptr):
    """
    Unpack 3-bit codes stored as 8 codes per 3 bytes (or 1 code per byte pre-unpacked / bit-sliced)
    and map through an 8-entry FP32 centroid LUT.
    Here `packed_u32` holds 10 codes (30 bits) per uint32 or 8 codes per 3-byte group.
    """
    # Example using 8-entry register lookup via polynomial/select or small shared LUT
    # For 8 centroids c0..c7 loaded once into registers:
    c0 = tl.load(lut_ptr + 0)
    c1 = tl.load(lut_ptr + 1)
    c2 = tl.load(lut_ptr + 2)
    c3 = tl.load(lut_ptr + 3)
    c4 = tl.load(lut_ptr + 4)
    c5 = tl.load(lut_ptr + 5)
    c6 = tl.load(lut_ptr + 6)
    c7 = tl.load(lut_ptr + 7)

    idx = packed_u8 & 0x7
    val = tl.where(idx == 0, c0, c1)
    val = tl.where(idx == 2, c2, val)
    val = tl.where(idx == 3, c3, val)
    val = tl.where(idx == 4, c4, val)
    val = tl.where(idx == 5, c5, val)
    val = tl.where(idx == 6, c6, val)
    val = tl.where(idx == 7, c7, val)
    return val * norms[:, None]
```

To pack $128$ 3-bit codes cleanly into $48$ bytes ($12 \times \text{uint32}$ without crossing 32-bit word boundaries awkwardly), group $32$ coordinates into $3$ `uint32` words ($96$ bits): words `0` and `1` store $10$ 3-bit codes each ($30$ bits), word `2` stores the remaining $12$ codes across its $32$ bits ($10 + 10 + 12 = 32$ codes, using $96$ bits with only $4$ bits of padding per $32$ coordinates). Every warp load fetches contiguous `uint32` words at 128-bit coalesced alignment, keeping decode attention purely bandwidth-bound at $5\times$ higher effective KV capacity.
