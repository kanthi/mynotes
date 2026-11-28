---
title: Inspecting PTX, SASS, and Triton IR
---

# Inspecting PTX, SASS, and Triton IR

## Thesis

Nsight Compute (`ncu`) tells you *which* hardware bottleneck hit your kernel—register spills, uncoalesced global loads, shared-memory bank conflicts, or scoreboard stalls. **PTX, SASS, and Triton IR tell you *why* the compiler emitted that instruction sequence** and whether your source edit actually fixed it. Treating the compiler as a black box turns kernel optimization into superstition; reading intermediate and assembly artifacts turns it into deterministic engineering.

![Compiler IR inspection ladder showing CUDA PTX to SASS and Triton TTIR, TTGIR, and LLIR lowering stages mapped to spills, layout conversions, and stalls.](../../images/diagram-ptx-sass-triton-ir.svg)

## Mental model

CUDA and Triton both pass through multiple lowering stages before a single warp executes on an SM:

| Artifact | Scope & Abstraction | What You Can Diagnose Here | Tool / API |
| :--- | :--- | :--- | :--- |
| **PTX** | Virtual NVIDIA ISA (SSA-like, unlimited `%r`/`%f` virtual registers) | Whether `cp.async`, TMA, `ld.global.ca`, or FMA fusion survived front-end optimization | `nvcc --ptx`, `cuobjdump --dump-ptx` |
| **SASS** | Real SM binary ISA (`R0`–`R255` physical registers, real scheduling & stalls) | **Register spills (`STL`/`LDL`)**, load width (`LDG.E.32` vs `.128`), Tensor Core ops (`HMMA`/`HGMMA`), `BAR`/`DEPBAR` waits | `cuobjdump --dump-sass`, `nvdisasm -c` |
| **TTIR** | Triton target-independent tensor IR (`tt.load`, `tt.dot`) | Whether Python control flow, broadcasting, and operator fusions lowered cleanly | `compiled.asm["ttir"]` |
| **TTGIR** | Triton GPU IR (`#blocked`, `#mma`, `#shared` layouts) | **Hidden SMEM round-trips (`ttg.convert_layout`)**, async software-pipeline stages, swizzled shared layouts | `compiled.asm["ttgir"]` |
| **LLIR** | LLVM IR right before PTX codegen | Vectorized pointer math, unrolled loop bodies, predicate spills | `compiled.asm["llir"]` |

> [!IMPORTANT]
> **PTX does not show register spills or final instruction scheduling**
>
> PTX uses an unbounded pool of virtual registers (`%r1`, `%r2`, ...). Physical register allocation, spilling to local memory (`STL`/`LDL`), and warp-scheduler stall hints happen inside **`ptxas`** when lowering PTX to **SASS**. Always inspect SASS (or `ptxas --ptxas-options=-v` / `compiled.n_spills`) to confirm zero spills.

## Worked examples

### 1. Inspecting CUDA `ptxas`, PTX, and SASS (`cuobjdump` / `nvdisasm`)

Always compile with `-O3 -lineinfo` (never `-G`) so SASS instructions map cleanly back to CUDA source lines without disabling optimization.

```bash
# 1. Print register count, static SMEM, constant banks, and spill bytes per kernel
nvcc -O3 -lineinfo -arch=sm_90 --ptxas-options=-v gemm.cu -o gemm

# 2. Emit human-readable PTX only
nvcc -O3 -lineinfo -arch=sm_90 -ptx gemm.cu -o gemm.ptx

# 3. Dump SASS with source-line interleaving from a compiled binary or fatbin
cuobjdump --dump-sass --lineinfo gemm > gemm.sass

# 4. Extract cubin and inspect control-flow graph + register live ranges with nvdisasm
nvcc -O3 -lineinfo -arch=sm_90 -cubin gemm.cu -o gemm.cubin
nvdisasm -c -g -life-range-mode=all gemm.cubin > gemm.nvdisasm.txt
```

What to grep for immediately in `ptxas` and `gemm.sass`:

```text
# Good ptxas output (0 spills, high occupancy headroom):
ptxas info : Compiling entry function '_Z11warptile_f16...' for 'sm_90'
ptxas info : Used 128 registers, used 1 barriers, 32768 bytes smem

# Bad ptxas output (spilling registers to local DRAM!):
ptxas info : Used 64 registers, 128 bytes stack frame, 96 bytes spill stores, 144 bytes spill loads
```

Inside `gemm.sass`, four instruction patterns pinpoint microarchitectural bugs:

1. **`STL` / `LDL` (Store/Load Local):** Every `STL`/`LDL` inside a hot inner loop is a register spill hitting L1/L2/HBM. Fix by shrinking accumulator tiles, reducing `num_stages`, or relaxing `__launch_bounds__(threads, minBlocks)`.
2. **`LDG.E.32` instead of `LDG.E.128` (or `LDG.E.U128`):** The compiler failed to vectorize 4-byte loads into 16-byte transactions—usually because pointers lack `__restrict__`, base alignment is unknown, or row strides are odd.
3. **`LDS` without `LDSM` / bank-conflict-prone offsets:** Unaligned shared-memory loads before `HMMA` force scalar `LDS.32` chains instead of matrix-tile `LDSM.16.M88.4` (`ldmatrix`).
4. **Unexpected `MUFU.EX2` / `F2F` inside Tensor Core loops:** Type conversions (`fp16` → `fp32` → `fp16`) or special math unit (`MUFU`) calls placed *inside* the $K$-reduction loop instead of the epilogue.

### 2. Dumping and reading Triton IR (`TTIR`, `TTGIR`, `LLIR`, `SASS`)

You can inspect every Triton compiler stage directly from Python—even when cross-compiling for a GPU architecture without running it—by calling `triton.compile` or inspecting a warmed-up kernel's `.asm` dictionary.

```python
# inspect_triton_ir.py — Dump TTIR, TTGIR, LLIR, PTX, and register/spill stats
import triton
import triton.language as tl
from triton.compiler import ASTSource


@triton.jit
def vec_scale_kernel(x_ptr, out_ptr, scale, n, BLOCK: tl.constexpr):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < n
    x = tl.load(x_ptr + offs, mask=mask, other=0.0)
    tl.store(out_ptr + offs, x * scale, mask=mask)


def compile_and_inspect(target_arch: str = "sm_90"):
    src = ASTSource(
        fn=vec_scale_kernel,
        signature={"x_ptr": "*fp16", "out_ptr": "*fp16", "scale": "fp32", "n": "i32"},
        constexprs={"BLOCK": 1024},
    )
    compiled = triton.compile(src, target=triton.backends.compiler.GPUTarget("cuda", 90, 32))
    print("n_regs:", compiled.metadata.num_regs)
    print("n_spills:", compiled.metadata.n_spills)
    print("shared_bytes:", compiled.metadata.shared)
    for stage in ("ttir", "ttgir", "llir", "ptx"):
        text = compiled.asm.get(stage, "")
        print(f"=== {stage.upper()} ({len(text.splitlines())} lines) ===")
```

You can also enable automatic IR dumping for any PyTorch + Triton workload with environment variables:

```bash
# Dump every compiled Triton kernel's TTIR/TTGIR/LLIR/PTX into ./triton_ir_dump
MLIR_ENABLE_DUMP=1 TRITON_DUMP_IR=1 TRITON_IR_DUMP_DIR=./triton_ir_dump python3 bench.py

# Print PTXAS register/spill stats during Triton JIT compilation
TRITON_PRINT_AUTOTUNING=1 python3 bench.py
```

**Reading `ttg.convert_layout` in TTGIR:**

The single most valuable diagnostic in **TTGIR** is `ttg.convert_layout`. Triton represents every register tensor with an explicit distributed layout (`#blocked`, `#nvidia_mma`, `#dot_op`, `#slice`). When two consecutive ops require incompatible register ownership—for example, reducing across `axis=1` after a `tl.dot` or transposing before a store—Triton inserts `ttg.convert_layout`.

```text
// Expensive TTGIR pattern: forces an SMEM allocation + barrier round-trip inside a loop!
%14 = ttg.convert_layout %13 : tensor<128x64xf16, #mma> -> tensor<128x64xf16, #shared>
%15 = ttg.local_load %14 : !ttg.memdesc<128x64xf16, #shared> -> tensor<128x64xf16, #dot_op>
```

If a `convert_layout` sits **inside a hot `for` loop**, check whether changing `BLOCK_M`/`BLOCK_N`, `num_warps`, or `tl.trans` ordering keeps operands in matching `#mma` / `#dot_op` layouts so the conversion happens in registers or disappears entirely.

### 3. Automated compiler-artifact linter (CPU runnable)

In automated kernel engineering and AI-agent optimization loops, an agent should never guess whether a change spilled registers or dropped vector width—it should parse `ptxas`, SASS, and TTGIR automatically. The script below runs anywhere on CPU against sample artifacts to demonstrate the exact pattern rules.

```python
# ir_linter.py — Automated diagnostic linter for ptxas, SASS, and TTGIR dumps
import re

SAMPLE_PTXAS = """
ptxas info : Compiling entry function 'attn_fwd' for 'sm_90'
ptxas info : Used 168 registers, 256 bytes stack frame, 64 bytes spill stores, 96 bytes spill loads
ptxas info : Used 65536 bytes smem
"""

SAMPLE_SASS = """
        LDG.E.128 R4, [R2.64] ;
        LDG.E.32 R8, [R10.64] ;
        STL [R1+0x10], R12 ;
        HGMMA.64x128x16.F32.BF16 R16, desc[UR4], desc[UR6] ;
        LDL R12, [R1+0x10] ;
"""

SAMPLE_TTGIR = """
  %8 = tt.dot %6, %7, %arg3 : tensor<64x32xf16, #ttg.dot_op<{opIdx = 0, parent = #mma}>>
  %9 = ttg.convert_layout %8 : tensor<64x64xf32, #mma> -> tensor<64x64xf32, #blocked>
  %10 = ttg.convert_layout %9 : tensor<64x64xf32, #blocked> -> tensor<64x64xf32, #mma>
"""


def lint_artifacts(ptxas_log: str, sass: str, ttgir: str) -> list[str]:
    findings: list[str] = []

    spill_match = re.search(r"(\d+)\s+bytes spill stores,\s+(\d+)\s+bytes spill loads", ptxas_log)
    if spill_match and (int(spill_match.group(1)) > 0 or int(spill_match.group(2)) > 0):
        findings.append(
            f"SPILL: ptxas reports {spill_match.group(1)}B spill stores / {spill_match.group(2)}B spill loads."
        )

    stl_count = len(re.findall(r"\b(?:STL|LDL)\b", sass))
    if stl_count:
        findings.append(f"SASS_SPILL: {stl_count} local-memory spill ops (STL/LDL) found in SASS.")

    narrow_loads = len(re.findall(r"\bLDG\.E(?:\.\w+)?\.32\b", sass))
    wide_loads = len(re.findall(r"\bLDG\.E(?:\.\w+)?\.128\b", sass))
    if narrow_loads and wide_loads:
        findings.append(
            f"VECTOR_WIDTH: {narrow_loads} narrow LDG.E.32 loads alongside {wide_loads} LDG.E.128 loads."
        )

    converts = re.findall(r"ttg\.convert_layout\s+.*?:.*#(\w+).*->.*#(\w+)", ttgir)
    if len(converts) >= 2:
        findings.append(f"TTGIR_LAYOUT: {len(converts)} convert_layout transitions ({converts}); check for SMEM round-trips.")

    return findings


if __name__ == "__main__":
    for msg in lint_artifacts(SAMPLE_PTXAS, SAMPLE_SASS, SAMPLE_TTGIR):
        print(msg)
```

## Trap

**Optimizing PTX instead of SASS—and stripping `-lineinfo` in production builds.**

Two common mistakes derail IR inspection:

1. **Trusting PTX register counts or dead-code guesses.** Hand-tweaking CUDA source to look cleaner in PTX often has zero effect—or backfires—because `ptxas` aggressively reorders instructions, packs predicates, and allocates physical registers differently across SM80 vs. SM90 vs. SM100. Always check the target SM's SASS.
2. **Assuming `convert_layout` in TTGIR is always bad.** A `convert_layout` in the **epilogue** (after the $K$-loop finishes) is normal and cheap when writing final results to global memory. Only `convert_layout` instructions *inside* the inner reduction loop or paired with `local_alloc`/`local_store` threaten throughput.

## Boring rule

Whenever a kernel misses its Roofline target by >15%, run a three-line IR check before rewriting the algorithm:

1. Check `ptxas -v` / `compiled.metadata.n_spills` for **0 spill bytes**.
2. Grep SASS for `STL`/`LDL` (spills) and `LDG.E.32` (unvectorized loads), and verify Tensor Core ops (`HMMA` / `WGMMA` / `UTCQMMA`) appear in the hot loop.
3. Inspect TTGIR for unexpected `ttg.convert_layout` inside the reduction loop.

## Try this

1. Take any Triton GEMM or FlashAttention kernel from earlier chapters, compile it for `sm_80` and `sm_90` using `triton.compile`, and diff `compiled.metadata.num_regs` and `compiled.asm["ttgir"]`.
2. Add `__launch_bounds__(256, 4)` to a register-heavy CUDA kernel, re-run `nvcc --ptxas-options=-v`, and observe how `ptxas` trades register spills (`STL`/`LDL`) to hit 4 blocks/SM.
3. Add `tl.multiple_of` and `tl.max_contiguous` hints to a Triton pointer offset and verify in SASS whether `LDG.E.32` promotes to `LDG.E.128`.

## Sources

- [NVIDIA CUDA Binary Utilities (`cuobjdump` and `nvdisasm`)](https://docs.nvidia.com/cuda/cuda-binary-utilities/index.html)
- [NVIDIA PTX ISA Reference](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html)
- [OpenAI Triton Compiler Passes (`TTIR` / `TTGIR` / `LLIR`)](https://triton-lang.org/main/dialects/TritonGPU.html)
- [Nsight Compute Source & SASS Correlation Guide](https://docs.nvidia.com/nsight-compute/NsightCompute/index.html#source-page)
