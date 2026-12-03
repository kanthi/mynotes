---
title: Inspecting PTX, SASS, and Triton IR
---

# Inspecting PTX, SASS, and Triton IR

Source code and high-level profiler summaries rarely explain why a kernel misses its hardware ceiling. A CUDA kernel that looks coalesced in C++ can emit 32-bit `LDL`/`STL` register spills in machine code; a Triton kernel that looks clean in Python can insert shared-memory layout conversions between every loop iteration. Diagnosing these bottlenecks requires reading the compiler's intermediate representations (IR) and final machine assembly.

![Compiler IR inspection ladder mapping CUDA PTX-to-SASS and Triton TTIR, TTGIR, and LLIR lowering stages mapped to spills, layout conversions, and stalls](../../images/diagram-ptx-sass-triton-ir.svg)

## The CUDA Compilation Pipeline: PTX vs. SASS

`nvcc` compiles CUDA C++ in two distinct stages:

1. **Frontend to PTX (`cicc` / `nvvm`)**: CUDA C++ is lowered to NVVM IR (an LLVM-based IR) and then to **PTX** (Parallel Thread Execution), a virtual ISA with an infinite virtual register file (`%r`, `%rd`, `%f`), abstract memory spaces (`.global`, `.shared`, `.local`, `.param`), and target-family capabilities such as `compute_90a`.
2. **Assembler to SASS (`ptxas`)**: `ptxas` lowers PTX into **SASS** (Streaming Assembler), the actual binary microarchitecture ISA executed by a specific SM (`sm_80`, `sm_90a`, `sm_100a`). `ptxas` performs physical register allocation, instruction scheduling, predication, and dependency barrier assignment.

> [!IMPORTANT]
> PTX is **not** what runs on the GPU. An optimization that looks good in PTX (such as keeping a small array in virtual registers) can collapse in `ptxas` if physical register pressure forces those values into thread-local memory (`.local`, backed by L1/L2/HBM). Always verify register allocation and instruction scheduling in SASS.

### Extracting PTX, SASS, and `ptxas` Diagnostics

Compile with `-lineinfo` so SASS instructions map back to source lines, and pass `-Xptxas -v` to print physical resource usage per kernel:

```bash
nvcc -O3 -arch=sm_90a -lineinfo -Xptxas="-v,-warn-spills" kernel.cu -o kernel
```

Representative `ptxas` output:

```text
ptxas info    : Compiling entry function '_Z11gemm_kernelPKfS0_Pfiii' for 'sm_90a'
ptxas info    : Function properties for _Z11gemm_kernelPKfS0_Pfiii
    64 bytes stack frame, 128 bytes spill stores, 128 bytes spill loads
ptxas info    : Used 168 registers, used 1 barriers, 49152 bytes smem, 392 bytes cmem[0]
```

Any non-zero `spill stores` or `spill loads` means `ptxas` ran out of physical registers (given the active occupancy target or [`__launch_bounds__`](01b-launch-bounds-and-register-pressure.md)) and inserted local-memory traffic. To inspect the generated PTX and SASS directly:

```bash
# Emit PTX with source line correlation
nvcc -O3 -arch=sm_90a -lineinfo -ptx kernel.cu -o kernel.ptx

# Disassemble SASS with C++ source interleaving and control-flow graph
cuobjdump --dump-sass kernel > kernel.sass
nvdisasm -c -g kernel.cubin > kernel_annotated.sass
```

## Reading SASS: Opcodes, Spills, and Control Words

SASS instructions encode both the operation and the hardware scheduling metadata. On modern NVIDIA architectures (Ampere, Hopper, Blackwell), instructions are 128-bit wide: 64 bits for the opcode/operands and 64 bits for the **scheduler control word**.

```text
/*0140*/  LDG.E.128.CONSTANT R8, [R2.64+0x40] ;      /* 0x000e20000c1e1981 */
/*0150*/  STS.128 [R12], R8 ;                        /* 0x000fe20000000800 */
/*0160*/  LDS.128 R16, [R14+0x80] ;                  /* 0x000e220000000900 */
/*0170*/  HMMA.16816.F32 R20, R16, R24, R20 ;        /* 0x000fc40000000000 */
```

Key SASS patterns to recognize immediately:

| SASS Pattern | Meaning | Diagnostic Signal |
| :--- | :--- | :--- |
| `LDG.E.128` / `STG.E.128` | 16-byte global load/store (`float4`) | Healthy vectorized global traffic |
| `LDG.E` (32-bit) x4 | Uncoalesced or unaligned scalar loads | Missed vectorization (`__align__(16)` or pointer aliasing) |
| `LDL` / `STL` | Local memory load/store | **Register spill** or dynamic indexing into register array |
| `LDS` / `STS` | Shared memory load/store | Check for 32-bit vs 128-bit width and [bank conflicts](03-shared-memory-bank-conflicts.md) |
| `HMMA` / `GMMA` | Ampere/Hopper Tensor Core MMA | Expected compute backbone for GEMM/Attention |
| `FFMA` / `HFMA2` / `MUFU.EX2` | CUDA core FMA / fast exponential | Softmax / epilogue / address arithmetic |
| `BAR.SYNC` / `WARPSYNC` | CTA barrier / warp convergence | Synchronization points |

### Decoding the SASS Stall and Scoreboard Fields

Because GPUs issue instructions in-order per warp without out-of-order hardware, `ptxas` encodes static stall counts and dynamic scoreboard barriers into every SASS instruction's control word:

- **Stall count (`0`–`15`)**: Number of cycles the warp scheduler must wait before issuing the *next* instruction from the same warp (used for fixed-latency arithmetic like `FFMA` = 4 cycles).
- **Yield flag**: Hints the warp scheduler to switch to another eligible warp.
- **Write barrier (`WR0`–`WR5`)**: Attached to variable-latency instructions (`LDG`, `LDS`, `HMMA`). Sets a hardware scoreboard bit until data returns.
- **Read/Wait barrier mask (`WAIT`)**: Attached to a consumer instruction, stalling the warp until the specified scoreboard bit clears.

In [Nsight Compute](01d-nsight-compute-basics.md) (`ncu`), the **Source** view correlates PC-sampled warp stalls directly to SASS lines:

- **`Stall Long Scoreboard`**: The warp is waiting on a `WAIT` barrier for `LDG` (global/L2/HBM) or `LDL` (spill). Fix by increasing ILP, prefetching earlier, or adding pipeline stages.
- **`Stall Short Scoreboard`**: Waiting on `LDS` (shared memory) or `MUFU` (transcendentals like `EX2`).
- **`Stall LG Throttle`**: The Load/Store global queue is full; batch scalar loads into `.128` vector loads or reduce redundant address math.
- **`Stall MIO Throttle`**: Shared memory or special-function unit input queue is full; check bank conflicts or `LDS` instruction count.

> [!TIP]
> If an inner loop shows `LDL`/`STL` instructions, verify first whether an array indexed inside the loop had a non-constant index at compile time. Unrolling with `#pragma unroll` often converts `LDL`/`STL` into pure registers if the index becomes statically known.

## The Triton 3.x Lowering Ladder

Triton replaces CUDA C++'s thread-level model with a **tile-level** model, performing layout assignment, shared-memory staging, and software pipelining in MLIR passes before hitting LLVM. Every Triton kernel passes through five IR stages:

1. **Python AST $\to$ TTIR (Triton IR)**: Target-independent MLIR operating on logical tensors (`tt.load`, `tt.dot`, `arith.addf`). No thread IDs, warps, or shared memory exist yet.
2. **TTIR $\to$ TTGIR (TritonGPU IR)**: Target-aware MLIR that assigns **layouts** to every tensor (`#triton_gpu.blocked`, `#triton_gpu.nvidia_mma`, `#triton_gpu.shared`), inserts `ttg.convert_layout` ops where producer and consumer layouts disagree, and lowers loops into `ttg.async_copy_global_to_local` / TMA stages (`num_stages`).
3. **TTGIR $\to$ LLIR (LLVM IR)**: Lowers tile ops into per-thread scalar/vector LLVM IR with `nvvm.*` intrinsics (`nvvm.mma.sync`, `nvvm.cp.async`, `nvvm.bar.sync`).
4. **LLIR $\to$ PTX**: Standard LLVM NVPTX backend.
5. **PTX $\to$ SASS**: `ptxas` invoked by the Triton driver.

### Dumping Triton IRs Programmatically

You can inspect every stage from Python without external tools, or dump all compiled kernels from any script via environment variables:

```bash
# Dump TTIR, TTGIR, LLIR, PTX, and CUBIN for every compiled Triton kernel
export TRITON_KERNEL_DUMP=1
export TRITON_DUMP_DIR=./triton_dumps
python run_kernel.py
```

In Python, inspecting the compiled kernel object gives immediate access to each stage:

```python
import triton
import triton.language as tl

@triton.jit
def add_kernel(x_ptr, y_ptr, out_ptr, n, BLOCK: tl.constexpr):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < n
    x = tl.load(x_ptr + offs, mask=mask)
    y = tl.load(y_ptr + offs, mask=mask)
    tl.store(out_ptr + offs, x + y, mask=mask)

# After compiling/running once:
compiled = add_kernel.warmup(x, y, out, n, BLOCK=1024, grid=(1,))
print(compiled.asm["ttir"])
print(compiled.asm["ttgir"])
print(compiled.asm["ptx"])
```

## Diagnosing Triton Pathologies in TTGIR

Most Triton performance surprises happen between **TTIR** and **TTGIR**, long before `ptxas` sees the code. Three patterns dominate real-world profiling:

### 1. Expensive `convert_layout` Round-Trips

When a `tt.dot` output (which has `#triton_gpu.nvidia_mma` layout) feeds an elementwise op or reduction that expects a `#triton_gpu.blocked` layout, or when two `tt.dot` calls disagree on operand layouts (common in fused attention where $P = \text{softmax}(QK^\top)$ feeds $P V$), TTGIR inserts `triton_gpu.convert_layout`:

```mlir
%0 = tt.dot %a, %b, %acc : tensor<128x64xf16, #dot_a> * tensor<64x64xf16, #dot_b> -> tensor<128x64xf32, #mma>
%1 = triton_gpu.convert_layout %0 : tensor<128x64xf32, #mma> -> tensor<128x64xf32, #blocked>
```

Not all `convert_layout` ops are expensive: converting within the same warp/register distribution is free or uses `SHFL.IDX`. However, if TTGIR lowers `convert_layout` into `ttg.local_alloc` + `ttg.local_store` + `ttg.barrier` + `ttg.local_load`, it is round-tripping the entire tile through shared memory. Look for `local_alloc` in TTGIR inside inner loops; restructuring `num_warps` or tile dimensions (`BLOCK_M`, `BLOCK_N`) often eliminates the shared-memory bounce.

### 2. Failed Software Pipelining (`num_stages`)

When `num_stages > 1`, Triton attempts to convert `tt.load` inside `scf.for` into asynchronous multi-buffered `cp.async` (Ampere) or TMA (Hopper) loads overlapped with `tt.dot`. If the loop contains data-dependent control flow or unsupported indexing, Triton silently falls back to synchronous loads. Verify in TTGIR that `ttg.async_copy_global_to_local` and `ttg.async_commit_group` / `ttg.async_wait` appear inside the loop body, rather than a blocking `tt.load` followed immediately by `tt.dot`.

### 3. Register Pressure in LLIR and PTX

Triton defaults to `num_warps=4` (128 threads/CTA). With large tile shapes (e.g., `128x128` `fp32` accumulators), each thread holds:

$$\text{Accumulator registers/thread} = \frac{128 \times 128}{128} = 128\text{ registers}$$

Add operand staging, address arithmetic, and loop counters, and `ptxas` exceeds the 255-register hardware limit per thread, spilling to `LDL`/`STL`. Checking `compiled.n_spills` and `compiled.n_regs` in Python catches this immediately:

```python
print(f"regs/thread={compiled.n_regs}, spills={compiled.n_spills}")
```

If `n_spills > 0`, increase `num_warps` from `4` to `8` (halving registers per thread) or shrink `BLOCK_M`/`BLOCK_N`.

## Systematic Inspection Workflow

1. **Measure first**: Run `ncu` or PyTorch Profiler to identify whether the kernel is compute-bound, memory-bound, or latency/stall-bound.
2. **Check `ptxas` / `compiled.n_spills`**: Eliminate any `LDL`/`STL` register spills before tuning anything else.
3. **For Triton, inspect TTGIR**: Verify `async_copy` / TMA pipelining is active and audit `convert_layout` ops inside inner loops for unexpected `local_alloc`/`barrier` pairs.
4. **For CUDA/CuTe, inspect SASS**: Map the top `ncu` stall reasons (`Long Scoreboard`, `Short Scoreboard`, `MIO Throttle`) to specific `LDG`, `LDS`, `HMMA`/`GMMA`, and `WAIT` instructions.
