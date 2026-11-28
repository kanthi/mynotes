---
title: 'Low-Bit Quantization Kernels: Marlin W4A16/W4A8, Block FP8, and MXFP8'
---

# Low-Bit Quantization Kernels: Marlin W4A16/W4A8, Block FP8, and MXFP8

## Thesis

Hardware **NVFP4** on Blackwell (`SM100`, covered in [Blackwell & NVFP4](05-blackwell-and-nvfp4.md)) executes 4-bit matrix multiplication natively in Tensor Cores—but most production clusters today still run on **Ampere (`SM80`)** and **Hopper (`SM90`)**, where Tensor Cores accept **FP16/BF16**, **INT8**, or **FP8**, not INT4. Serving 4-bit weights (**W4A16 / W4A8**) and accurate 8-bit models (**Block-wise FP8** and **OCP MXFP8**) at peak speed requires kernel designs built around two ideas: **in-register dequantization with zero SMEM round-trips** (Marlin) and **fine-grained block scaling promoted in CUDA cores** (DeepSeek-V3 / DeepGEMM).

![Low-bit quantization kernels comparing Marlin-style W4A16 packed uint32 in-register lop3 and FP16 magic-bias dequantization against per-tensor FP8, block-wise 1x128 and 128x128 FP8, and OCP MXFP8.](../../images/diagram-low-bit-quantization-marlin-fp8.svg)

## Mental model

| Format / Kernel | Precision (Act × Wt) | Scale Granularity | Bottleneck Solved | Primary Silicon |
| :--- | :--- | :--- | :--- | :--- |
| **Marlin W4A16** | FP16/BF16 × INT4 | Per-group (e.g., `g=128`) FP16 | **HBM weight bandwidth** in decode (`M ≤ 64`) | Ampere (`SM80`), Ada (`SM89`), Hopper (`SM90`) |
| **Marlin / QServe W4A8** | INT8/FP8 × INT4 | Group + per-channel | **2× Tensor Core compute** + 4× smaller weights | Ada (`SM89`), Hopper (`SM90`) |
| **Per-Tensor FP8** | E4M3 × E4M3 | 1 scalar per matrix | Fast `wgmma`, but outlier channels clip precision | Hopper (`SM90`) |
| **Block-Wise FP8** | E4M3 × E4M3 | `1×128` (Act) + `128×128` (Wt) FP32 | Stops outliers + fixes Hopper FP8 accumulator precision | Hopper (`SM90` / DeepGEMM) |
| **OCP MXFP8** | E4M3 × E4M3 | `1×32` with `E8M0` ($2^e$) scale | Hardware-fused microscaling inside Tensor Cores | Blackwell (`SM100`) |

## Worked examples

### 1. Marlin-style W4A16: preshuffling + the FP16 magic-bias register trick

In small-batch LLM decoding ($M \in [1, 32]$), a dense `FP16` matmul spends >95% of its time streaming weights from HBM. Quantizing weights to **INT4** cuts HBM bytes by **4×**—but only if dequantizing INT4 back to FP16 does not create an instruction bottleneck or extra SMEM traffic!

**Marlin** (Frantar et al., 2024) hits near-ideal 4× decode speedups using four kernel tricks working together:

1. **Offline weight preshuffling:** Instead of storing weights row-major and permuting in shared memory at runtime, an offline packer reorders the `uint32` words (each holding **8 packed INT4 nibbles**) to match the *exact* thread-to-register layout required by Ampere/Hopper `mma.sync.m16n8k16`. A single coalesced `LDG.E.128` / `cp.async` loads weights straight toward their final MMA fragments.
2. **Interleaved nibble order (`0, 2, 4, 6, 1, 3, 5, 7`):** Packing even nibbles and odd nibbles into alternating bit positions lets one bitmask + shift extract two FP16 values into a packed `half2` register in parallel.
3. **The FP16 magic-bias trick (`lop3` + `hsub2`, zero `I2F` stalls):** Converting integer bits directly via `int2float` (`I2F`) burns slow conversion pipes. Instead, Marlin masks a 4-bit unsigned integer $q \in [0, 15]$ into the mantissa bits of `FP16(1024.0)` (`0x6400`), because in IEEE-754 half precision ($1\text{ sign} + 5\text{ exp} + 10\text{ mantissa}$), exponent `25` (`bias 15 + 10`) means the low 4 mantissa bits have **weight $2^0 = 1$**! Subtracting `1024.0 + 8.0` (`1032.0`, for zero-point 8) in a single `FP16` `hsub2` gives the exact signed float `q - 8` in 2 instructions:

```cuda
// marlin_dequant.cuh — Classic lop3 + FP16 magic-bias INT4->half2 register unpack (illustrative CUDA)
__device__ __forceinline__ void unpack_int4_to_half2(uint32_t q_packed, half2* out4) {
    // q_packed holds 8x 4-bit unsigned ints (zero-point = 8) interleaved as [n1, n0, ...]
    const uint32_t LO_MASK  = 0x000F000F;
    const uint32_t HI_MASK  = 0x00F000F0;
    const uint32_t FP16_EXP = 0x64006400; // Two packed FP16(1024.0) exponents
    const half2    BIAS     = __floats2half2_rn(-1032.0f, -1032.0f); // -(1024 + 8)
    const half2    BIAS_HI  = __floats2half2_rn(-1024.0f, -1024.0f);

    // 1. Low nibbles: (q & 0x000F000F) | 0x64006400  --> FP16(1024 + q)
    uint32_t lo0 = (q_packed & LO_MASK) | FP16_EXP;
    // 2. High nibbles shifted into bits [7:4] have weight 1/16 unless shifted, or use scale=1/16:
    //    Wait: in bit positions [7:4], value is 16*q, so FP16(1024 + 16*q) - 1024 gives 16*q,
    //    or shift right by 4 first so weight is 1.
    uint32_t hi0 = ((q_packed >> 4) & LO_MASK) | FP16_EXP;

    out4[0] = __hadd2(*reinterpret_cast<half2*>(&lo0), BIAS);
    out4[1] = __hadd2(*reinterpret_cast<half2*>(&hi0), BIAS);

    uint32_t lo1 = ((q_packed >> 8)  & LO_MASK) | FP16_EXP;
    uint32_t hi1 = ((q_packed >> 12) & LO_MASK) | FP16_EXP;
    out4[2] = __hadd2(*reinterpret_cast<half2*>(&lo1), BIAS);
    out4[3] = __hadd2(*reinterpret_cast<half2*>(&hi1), BIAS);
}
```

4. **Async global→SMEM prefetch + group scales:** `cp.async` double/triple-buffers upcoming compressed `K`-tiles while warps unpack and issue `mma.sync` on the current tile, multiplying by group scales (`g=128`) right before or inside the MMA accumulator.

### 2. Block-wise FP8 scaling (DeepSeek-V3 / DeepGEMM) and why Hopper needs CUDA-core promotion

Standard **per-tensor FP8** (`E4M3`, max representable value `448.0`) uses one scalar scale $s = \max|X| / 448$ for an entire `[M, K]` activation or `[K, N]` weight matrix. If a single outlier token or channel hits `200.0`, normal weights around `0.01` quantize into the bottom subnormal bits or flush to zero.

**Block-wise FP8** (DeepSeek-V3 / DeepGEMM) solves both accuracy *and* a subtle Hopper hardware limitation:

- **Fine-grained tiles:** Activations are quantized per **`1 × 128`** token-channel tile; weights are quantized per **`128 × 128`** block. Every block carries its own `fp32` scale.
- **Two-level accumulation (the Hopper `wgmma` fix):** Hopper's `wgmma.mma_async` with `fp8` inputs uses a reduced-precision internal accumulator (~14 mantissa bits) that loses accuracy over long `K` reductions (`K = 7168`). DeepGEMM therefore accumulates only one `BLOCK_K = 128` tile inside `wgmma`, then **promotes to CUDA-core `FFMA` (`fp32`)** every $K$-tile while applying the block scales:

$$C_{ij} \mathrel{+}= \left(s^{(A)}_{i, k} \cdot s^{(W)}_{k, j}\right) \cdot \text{WGMMA}\!\left(A^{\text{fp8}}_{i,k},\; W^{\text{fp8}}_{k,j}\right)$$

### 3. OCP MXFP8 (`1 × 32` + `E8M0` shared exponent)

The **Open Compute Project (OCP) Microscaling** specification standardizes **`MXFP8`** (and `MXFP4`): blocks of **32** `E4M3` elements share a single **8-bit `E8M0` scale factor**—an unsigned pure exponent $2^{e - 127}$ with **zero mantissa bits**. Because multiplying by $2^e$ only shifts the floating-point exponent without a multiplier circuit, **Blackwell (`SM100`) `tcgen05.mma`** fuses `MXFP8` scale multiplication directly inside Tensor Core hardware, eliminating DeepGEMM's CUDA-core promotion overhead.

### 4. Runnable lab: verify Marlin bit-trick & compare Per-Tensor, Block FP8, and MXFP8

This self-contained PyTorch script runs on CPU (no GPU needed) and verifies:
1. Exact bit-level equivalence of the **FP16 magic-bias dequantization** trick (`0x6400` exponent insertion) against ground-truth signed `int4` arithmetic.
2. Relative L2 quantization error across **Per-Tensor FP8**, **Block-Wise (`1×128`) FP8**, and **OCP MXFP8 (`1×32`, `E8M0`)** on a realistic tensor containing LLM channel outliers.

```python
# quant_kernels_lab.py — Verify Marlin FP16 magic-bias unpack + FP8/MXFP8 error comparison
import torch


def verify_marlin_magic_bias():
    """Verify IEEE-754 FP16(1024.0) bit-OR trick decodes every 4-bit int q in [0, 15]."""
    q = torch.arange(16, dtype=torch.int32)
    # Insert 4-bit integer into mantissa of FP16(1024.0) == 0x6400
    fp16_bits = (0x6400 | q).to(torch.uint16)
    decoded = fp16_bits.view(torch.float16).float() - 1032.0  # signed [-8, +7]
    expected = (q - 8).float()
    assert torch.equal(decoded, expected), f"Mismatch: {decoded} vs {expected}"
    print("Marlin FP16 magic-bias dequant (q in 0..15 -> [-8..7]): EXACT MATCH")


def _to_e4m3_roundtrip(x: torch.Tensor, scale: torch.Tensor) -> torch.Tensor:
    q = (x / scale.clamp(min=1e-12)).clamp(-448.0, 448.0).to(torch.float8_e4m3fn)
    return q.float() * scale


def per_tensor_fp8(x: torch.Tensor) -> torch.Tensor:
    scale = x.abs().amax() / 448.0
    return _to_e4m3_roundtrip(x, scale)


def blockwise_fp8(x: torch.Tensor, block_k: int = 128) -> torch.Tensor:
    orig = x.shape
    b = x.float().reshape(-1, block_k)
    scale = b.abs().amax(dim=-1, keepdim=True) / 448.0
    return _to_e4m3_roundtrip(b, scale).reshape(orig)


def mxfp8_e8m0(x: torch.Tensor, block_size: int = 32) -> torch.Tensor:
    """OCP MXFP8: 32-element block with power-of-two (E8M0) shared exponent scale."""
    orig = x.shape
    b = x.float().reshape(-1, block_size)
    amax = b.abs().amax(dim=-1, keepdim=True).clamp(min=1e-12)
    # Round scale up to exact power of 2 (E8M0: 8 exponent bits, 0 mantissa bits)
    exp = torch.ceil(torch.log2(amax / 448.0)).clamp(-127, 127)
    scale = torch.pow(2.0, exp)
    return _to_e4m3_roundtrip(b, scale).reshape(orig)


if __name__ == "__main__":
    verify_marlin_magic_bias()

    torch.manual_seed(0)
    x = torch.randn(64, 512)
    x[:, 7] *= 40.0    # Simulated transformer activation outlier channel
    x[12, 200] = 180.0 # Extreme token outlier

    for name, fn in [
        ("Per-Tensor FP8", per_tensor_fp8),
        ("Block-Wise FP8 (1x128)", blockwise_fp8),
        ("OCP MXFP8 (1x32, E8M0)", mxfp8_e8m0),
    ]:
        recon = fn(x)
        rel_l2 = ((x - recon).norm() / x.norm()).item()
        print(f"{name:24s} -> rel L2 error = {rel_l2:.5f}")
```

## Trap

**Running a naive W4A16 dequant kernel that materializes unpacked FP16 weights in global memory—or ignoring Hopper FP8 accumulator drift.**

Two mistakes turn quantization from a speedup into a regression:

1. **Two-kernel dequant (`dequant_int4_to_fp16` → `cublasHgemm`):** Writing unpacked FP16 weights back to HBM reads 0.5 bytes/param and writes **2 bytes/param**, then `cuBLAS` reads those 2 bytes/param again—total HBM traffic is **2.25× worse** than a normal FP16 GEMM! Always dequantize **in registers** fused with MMA.
2. **Accumulating `K >= 4096` purely inside Hopper `wgmma` FP8 accumulators:** Without periodic CUDA-core promotion (DeepGEMM's `128`-step `FFMA` rescale), long-K projections accumulate noticeable numerical drift on large MoE and linear layers.

## Boring rule

Match your quantization kernel to your hardware regime and batch size:

- **Decode (`M ≤ 64`) on Ampere/Hopper:** Use **W4A16 / W4A8 Marlin-style register dequant** (cuts HBM weight bytes 4×).
- **Prefill / Training on Hopper (`SM90`):** Use **Block-wise FP8 (`1×128` × `128×128`)** with CUDA-core FP32 promotion (`DeepGEMM` style).
- **Blackwell (`SM100`):** Move to hardware **`MXFP8`** (`1×32`, `E8M0`) or **`NVFP4`** (`1×16`, `E4M3`) executed natively inside `tcgen05.mma`.

## Try this

1. Run `quant_kernels_lab.py` on CPU and verify that `Block-Wise FP8` and `MXFP8` slash relative L2 error compared to `Per-Tensor FP8` on outlier tensors.
2. Extend `verify_marlin_magic_bias()` to decode two packed `int4` values into a `uint32` representing `half2` in parallel using vectorized shifts and masks.
3. Compare `MXFP8` (`1×32`, `E8M0` power-of-two scale) with `NVFP4` (`1×16`, `E4M3` fractional scale) from [Blackwell & NVFP4](05-blackwell-and-nvfp4.md): why does `NVFP4` need `E4M3` scales while `MXFP8` gets away with `E8M0`?

## Sources

- [Marlin: Mixed-Precision Auto-Regressive Parallel Inference on GPUs](https://github.com/IST-DASLab/marlin)
- [DeepGEMM: Clean and Efficient FP8 GEMM Kernels with Fine-Grained Scaling](https://github.com/deepseek-ai/DeepGEMM)
- [OCP Microscaling Formats (MX) Specification v1.0](https://www.opencompute.org/documents/ocp-microscaling-formats-mx-v1-0-spec-final-pdf)
- [Blackwell & NVFP4](05-blackwell-and-nvfp4.md)
