---
title: 'Low-Bit Quantization Kernels: Marlin W4A16/W4A8, Block FP8, and MXFP8'
---
# Low-Bit Quantization Kernels: Marlin W4A16/W4A8, Block FP8, and MXFP8

![Low-bit quantization kernels comparing Marlin-style W4A16 packed uint32 in-register lop3 and FP16 magic-bias dequantization against per-tensor FP8, block-wise 1x128 and 128x128 FP8, and OCP MXFP8](../../images/diagram-low-bit-quantization-marlin-fp8.svg)

Autoregressive LLM decoding at small batch sizes ($B \in [1, 32]$) operates deep inside the memory-bandwidth-bound regime. For a matrix-vector GEMV with weight matrix $W \in \mathbb{R}^{K \times N}$ and batch size $B$:

$$I(B) = \frac{2 B K N}{2(B K + K N + B N)} \approx B \quad \text{FLOP/byte (in FP16)}$$

On an H100 SXM ($989\text{ TFLOP/s}$ FP16 Tensor Core, $3.35\text{ TB/s}$ HBM3), the ridge point is $I^* = \frac{989 \times 10^{12}}{3.35 \times 10^{12}} \approx 295\text{ FLOP/byte}$. At $B = 1$, FP16 execution achieves $< 0.35\%$ of peak Tensor Core FLOP/s. Compressing weights from 16 bits to 4 bits (**W4A16**) cuts HBM weight traffic by $4\times$, raising effective arithmetic intensity $4\times$ and trading surplus ALU/CUDA Core cycles for in-register dequantization.

## Marlin W4A16 and W4A8: Zero-Overhead In-Register Dequantization

Naive INT4-to-FP16 kernels suffer from three bottlenecks:
1. **Shared-memory bank conflicts** when unpacking 4-bit nibbles into FP16 arrays in SMEM.
2. **Warp shuffle overhead** to match Tensor Core `mma.sync.m16n8k16` operand fragment layouts.
3. **Slow integer-to-float conversion** (`cvt.rn.f16.u32`) on every nibble.

**Marlin** eliminates all three through **offline weight repacking** and **in-register bit-manipulation**.

### Offline Repacking and `lop3.b32` + Magic-Bias Dequantization

Before inference, weights are permuted offline so that a single `uint32` loaded by one thread already contains the exact 8 4-bit weights needed by that thread's `mma.sync` fragment, interleaved in `[w0, w2, w4, w6, w1, w3, w5, w7]` order.

Inside the kernel, each thread unpacks 8 4-bit unsigned integers (`u4` $\in [0, 15]$) into four `half2` registers (`8 × fp16`) using only `lop3.b32` (3-input bitwise LUT) and an IEEE-754 **magic-bias trick**:

In IEEE-754 `fp16` (1 sign bit, 5 exponent bits, 10 mantissa bits, bias $= 15$), any number with exponent field $e = 25$ (representing $2^{25 - 15} = 2^{10} = 1024$) and mantissa $m \in [0, 1023]$ equals:

$$\text{fp16}(0, 25, m) = 1024.0 + m$$

The bit pattern of $1024.0$ in `fp16` is `0x6400`. Therefore, placing a 4-bit integer $u \in [0, 15]$ directly into the low 4 bits of `0x6400` yields the exact `fp16` value $1024.0 + u$, and subtracting `0x6400` (`1024.0`)—or `0x6408` (`1032.0`) for symmetric zero-point $z = 8$—converts two integers in parallel with a single `sub.f16x2` instruction, bypassing `i2f` conversion units entirely:

```cpp
#include <cuda_fp16.h>
#include <cstdint>

// Dequantizes 8 packed 4-bit unsigned weights in `q` into 4 half2 registers.
// `q` nibble layout after offline Marlin permutation:
//   bits [3:0]   -> w0, bits [7:4]   -> w4, ...
//   shifter shifts by 4 for the odd-indexed pair so lop3 extracts 2 nibbles at once.
__device__ __forceinline__ void dequant_u4_to_f16x2(
    uint32_t q, half2 (&frag)[4])
{
    constexpr uint32_t LO_MASK = 0x000F000F;
    constexpr uint32_t EXPONENT_MAGIC = 0x64006400; // {1024.0h, 1024.0h}
    constexpr uint32_t SUB_MAGIC = 0x64086408;      // {1032.0h, 1032.0h} (zero-point = 8)

    uint32_t* out = reinterpret_cast<uint32_t*>(frag);

    // Extract nibbles 0 & 4, 1 & 5, 2 & 6, 3 & 7 using PTX lop3 (LUT = 0xEA: (A & B) | C)
    // A = q (or shifted q), B = 0x000F000F, C = 0x64006400
    asm volatile("lop3.b32 %0, %1, %2, %3, 0xEA;\n"
                 : "=r"(out[0]) : "r"(q), "n"(LO_MASK), "n"(EXPONENT_MAGIC));
    asm volatile("lop3.b32 %0, %1, %2, %3, 0xEA;\n"
                 : "=r"(out[1]) : "r"(q >> 4), "n"(LO_MASK), "n"(EXPONENT_MAGIC));
    asm volatile("lop3.b32 %0, %1, %2, %3, 0xEA;\n"
                 : "=r"(out[2]) : "r"(q >> 8), "n"(LO_MASK), "n"(EXPONENT_MAGIC));
    asm volatile("lop3.b32 %0, %1, %2, %3, 0xEA;\n"
                 : "=r"(out[3]) : "r"(q >> 12), "n"(LO_MASK), "n"(EXPONENT_MAGIC));

    const half2 sub_bias = *reinterpret_cast<const half2*>(&SUB_MAGIC);
    #pragma unroll
    for (int i = 0; i < 4; ++i) {
        frag[i] = __hsub2(frag[i], sub_bias);
    }
}
```

By pairing this dequantizer with a **multi-stage `cp.async` global-to-shared pipeline** (double/triple-buffered in SMEM) and **parallel split-K reduction** across SMs when $N$ is small, Marlin sustains $>85\%$ of theoretical HBM bandwidth up to batch size $B \approx 64$.

In **W4A8** (INT4 weights, FP8 `E4M3` activations), the same `lop3` trick constructs `E4M3` bit patterns (`0x4000` / exponent bias 7) or converts `u4` to `fp8x4`, enabling Hopper `wgmma.mma_async.s8`/`e4m3` to double Tensor Core peak throughput from $989\text{ TFLOP/s}$ (FP16) to $1979\text{ TFLOP/s}$ (FP8) at larger batch sizes ($B \ge 64$).

## Block-Wise FP8 (`1×128` Activations, `128×128` Weights)

Per-tensor FP8 (`E4M3`, max representable value $448.0$) fails on large language models because activation channels exhibit systematic outliers ($10\times$–$100\times$ larger than median magnitudes), forcing the per-tensor scale $s = \frac{\max(|X|)}{448}$ to underflow small values to zero.

Fine-grained **block-wise FP8 scaling** (popularized in DeepSeek-V3 training and inference) bounds outliers locally without runtime channel permutation:
- **Activations $A \in \mathbb{R}^{M \times K}$:** Quantized in **$1 \times 128$** tiles along the reduction dimension $K$, with one `fp32` scale $s^A_{i, \lfloor k/128 \rfloor}$ per 128 elements.
- **Weights $B \in \mathbb{R}^{K \times N}$:** Quantized in **$128 \times 128$** square blocks, with one `fp32` scale $s^B_{\lfloor k/128 \rfloor, \lfloor n/128 \rfloor}$ per block.

### Two-Level FP32 Accumulation for Hopper WGMMA

Inside Hopper's FP8 Tensor Core instruction (`wgmma.mma_async.sync.aligned.m64nNk32.f32.e4m3.e4m3`), the internal hardware accumulator uses reduced precision (effectively ~14-bit / FP22 mantissa truncation across a $K$-group) before writing to FP32 registers. Over long $K$ reductions ($K = 7168$), accumulating purely inside WGMMA accumulates measurable drift.

Block-wise FP8 GEMM kernels solve this while applying the $1 \times 128$ and $128 \times 128$ scales in one unified **two-level accumulation** step:
1. Run `wgmma` over one $K_{\text{block}} = 128$ tile ($4$ consecutive `k=32` WGMMA instructions) into temporary FP32 registers $C_{\text{tmp}}$.
2. On CUDA Cores, multiply $C_{\text{tmp}}$ by $s^A_{i, b} \cdot s^B_{b, j}$ and accumulate into the true IEEE-754 FP32 register accumulator $C_{\text{acc}}$:

$$C_{\text{acc}} \leftarrow C_{\text{acc}} + \left(s^A_{i, b} \cdot s^B_{b, j}\right) \odot C_{\text{tmp}}$$

Because `FFMA` runs on CUDA Cores only once every $K = 128$ elements (every 4 WGMMA instructions), the scaling + promotion overhead is hidden behind the next `wgmma` pipeline stage.

> [!CAUTION]
> Never apply block-wise FP8 scales inside the inner `k=32` loop if $K_{\text{block}} = 128$; doing so quadruples CUDA Core `FFMA` pressure and stalls the WGMMA Tensor Core pipeline. Always align the promotion cadence to the quantization block size ($K_{\text{block}} = 128$).

## OCP MXFP8 and Hardware Block Scaling

The **Open Compute Project (OCP) Microscaling (MX)** standard formalizes block quantization in hardware (supported natively in Blackwell `tcgen05.mma.kind::mxf8f6f4.block_scale`).

| Format | Element Type | Block Size | Scale Format | Bits / Element (Effective) | Hardware Support |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Per-Tensor FP8** | `E4M3` / `E5M2` | Whole tensor | `FP32` (1 scalar) | $8.0$ | Hopper, Ada, CDNA3 |
| **Block FP8 (DeepSeek)** | `E4M3` | $1 \times 128$ / $128 \times 128$ | `FP32` | $8.25$ (act) / $8.002$ (wt) | Hopper (software promotion) |
| **OCP MXFP8** | `E4M3` / `E5M2` | $1 \times 32$ | `UE8M0` (8-bit exp) | $8.25$ | Blackwell (`tcgen05` hardware) |
| **NVFP4** | `E2M1` | $1 \times 16$ | `E4M3` (+ tensor `FP32`) | $4.5$ | Blackwell (`tcgen05` hardware) |

In **MXFP8**, every 32 contiguous elements along $K$ share an unsigned 8-bit pure-exponent scale **`UE8M0`** ($2^{e - 127}$, zero mantissa bits). Because `UE8M0` is a pure power of two, computing the scale requires only finding the maximum exponent in the 32-element vector—no floating-point division—and Blackwell's Tensor Cores multiply the 32-element `E4M3` dot products by $2^{e_A + e_B - 254}$ directly inside the systolic/MMA datapath with zero CUDA Core `FFMA` overhead.
