---
title: Triton → CUTLASS → CuTe-DSL
---

# Triton → CUTLASS → CuTe-DSL

GPU kernel engineering sits on a spectrum between **compiler automation** and **explicit hardware control**. Triton maximizes developer velocity by inferring thread layouts, shared memory staging, and software pipelining from block-level Python. CUTLASS C++ exposes every hardware primitive through CuTe's layout algebra, at the cost of heavy template metaprogramming and slow `nvcc` compile times. **CuTe-DSL** (introduced in CUTLASS 4.x) bridges both worlds: it brings CuTe's exact layout, `TiledMMA`, TMA, and Blackwell `tcgen05` abstractions into Python with sub-second MLIR/LLVM JIT compilation.

## Comparing the Three Abstractions

| Capability | Triton (3.x) | CUTLASS C++ (3.x) | CuTe-DSL (CUTLASS 4.x) |
| :--- | :--- | :--- | :--- |
| **Programming Unit** | Tile / Program (`tl.dot`, `tl.load`) | Thread / Warp Group / CTA (`Layout`, `Tensor`) | Thread / Warp Group / CTA (`cute.Layout`, `TiledMMA`) |
| **Shared Memory & Swizzle** | Compiler-managed | Explicit `Swizzle<B, M, S>` + `Layout` | Explicit `cute.make_swizzle` + `Layout` |
| **Warp Specialization & `setmaxnreg`** | Limited (compiler heuristics) | Full manual control | Full manual control in Python |
| **Compile Time** | ~0.2–1 s (JIT) | 30–120 s (`nvcc` C++ templates) | ~0.5–2 s (MLIR/LLVM JIT) |
| **Portability** | NVIDIA + AMD ROCm | NVIDIA only | NVIDIA only (Hopper / Blackwell focus) |
| **Debugging / IR** | TTIR / TTGIR / LLIR | C++ template errors / SASS | Python tracebacks + MLIR / PTX / SASS |

## CuTe's Core Algebra: `Layout = (Shape, Stride)`

Both CUTLASS C++ and CuTe-DSL are built on a single mathematical primitive: a **Layout** $L = (S, D)$ is a function mapping a logical coordinate $c$ (or tuple of coordinates) to a linear memory offset:

$$L(c) = \sum_{i} c_i \cdot d_i$$

where $S = (s_0, s_1, \dots)$ is the **Shape** and $D = (d_0, d_1, \dots)$ is the **Stride**. Shapes and strides can be nested arbitrarily (hierarchical tuples), allowing a single `Layout` object to represent a 2D matrix, a 4D blocked tile, or a thread-to-register mapping.

Four algebraic operations power every kernel in CuTe:

1. **Composition ($A \circ B$)**: Evaluates layout $A$ at the offsets produced by layout $B$: $(A \circ B)(c) = A(B(c))$. Used to apply a tile layout on top of a global tensor or a swizzle on top of shared memory.
2. **Complement ($\text{complement}(A, N)$)**: Finds the "rest" layout of size $N$ whose image is disjoint from $A$, used to tile a tensor cleanly.
3. **Logical Divide ($A \oslash B$)**: Splits layout $A$ into two modes: `(tile_elements, rest_of_tiles)` using $A \circ (B, \text{complement}(B, \text{size}(A)))$.
4. **Logical Product ($A \otimes B$)**: Repeats tile $A$ according to layout $B$, used to replicate a `TiledMMA` or `TiledCopy` atom across threads and blocks.

### Eliminating Bank Conflicts with `Swizzle<B, M, S>`

A 2D shared memory tile of shape `(64, 64)` in `fp16` with row-major stride `(64, 1)` has 32-way bank conflicts when accessed column-wise (because consecutive rows land in the same 32-bit shared memory banks). CuTe composes the tile layout with a bitwise XOR **Swizzle** functor `Swizzle<B, M, S>`:

$$\text{swizzle}(x) = x \oplus \left(\left(x \gg S\right) \ \& \ ((1 \ll B) - 1)\right) \ll M$$

For example, `Swizzle<3, 3, 3>` XORs bits `[6, 9)` (row bits) into bits `[3, 6)` (bank bits of 16-byte `int4` chunks), guaranteeing conflict-free 128-bit `LDS.128`/`STS.128` accesses in both row-major and TMA/WGMMA layouts.

## Writing a Tiled Kernel Across All Three Levels

Consider a tiled copy + `MMA` tile setup. In **Triton**, the compiler hides all thread and register mappings:

```python
import triton
import triton.language as tl

@triton.jit
def matmul_triton(a_ptr, b_ptr, c_ptr, M, N, K, stride_am, stride_ak,
                  stride_bk, stride_bn, stride_cm, stride_cn,
                  BM: tl.constexpr, BN: tl.constexpr, BK: tl.constexpr):
    pid_m = tl.program_id(0)
    pid_n = tl.program_id(1)
    rm = pid_m * BM + tl.arange(0, BM)
    rn = pid_n * BN + tl.arange(0, BN)
    rk = tl.arange(0, BK)

    acc = tl.zeros((BM, BN), dtype=tl.float32)
    for k in range(0, K, BK):
        a = tl.load(a_ptr + rm[:, None] * stride_am + (k + rk[None, :]) * stride_ak)
        b = tl.load(b_ptr + (k + rk[:, None]) * stride_bk + rn[None, :] * stride_bn)
        acc = tl.dot(a, b, acc)
    tl.store(c_ptr + rm[:, None] * stride_cm + rn[None, :] * stride_cn, acc.to(tl.float16))
```

In **CUTLASS C++ (CuTe)**, you explicitly construct the `Layout`, `TiledCopy`, and `TiledMMA` types at compile time:

```cpp
using namespace cute;

// 64x64 SMEM tile with 128-byte swizzle
auto smem_layout = composition(
    Swizzle<3, 3, 3>{},
    make_layout(make_shape(Int<64>{}, Int<64>{}), make_stride(Int<64>{}, Int<1>{}))
);

// Partition a global tensor into CTA tiles and thread-level slices
Tensor gA = local_tile(mA, make_shape(Int<64>{}, Int<64>{}), make_coord(blockIdx.x, _));
TiledCopy copy_a = make_tiled_copy(
    Copy_Atom<SM80_CP_ASYNC_CACHEALWAYS<uint128_t>, half_t>{},
    Layout<Shape<_16, _8>, Stride<_8, _1>>{}, // 128 threads: 16x8
    Layout<Shape<_1, _8>>{}                    // 8 fp16s (128-bit) per thread
);
ThrCopy thr_copy_a = copy_a.get_thread_slice(threadIdx.x);
Tensor tAgA = thr_copy_a.partition_S(gA);
Tensor tAsA = thr_copy_a.partition_D(sA);
copy(copy_a, tAgA(_, _, _, k_tile), tAsA);
```

In **CuTe-DSL (CUTLASS 4.x)**, the exact same CuTe algebra, `TiledCopy`, `TiledMMA`, and Hopper/Blackwell hardware intrinsics are written in Python, compiled via MLIR directly to CUBIN without `nvcc` template bottlenecks:

```python
import cutlass
import cutlass.cute as cute

@cute.kernel
def copy_and_mma_kernel(gA: cute.Tensor, gB: cute.Tensor, gC: cute.Tensor,
                        tiled_mma: cute.TiledMma, smem_layout: cute.ComposedLayout):
    tidx, _, _ = cute.arch.thread_idx()
    bidx, bidy, _ = cute.arch.block_idx()

    smem = cutlass.utils.SmemAllocator()
    sA = smem.allocate_tensor(gA.element_type, smem_layout, byte_alignment=128)

    # Partition global and shared tensors using identical CuTe algebra
    tA = cute.local_tile(gA, (64, 64), (bidx, None))
    thr_mma = tiled_mma.get_slice(tidx)
    tCrA = thr_mma.make_fragment_A(thr_mma.partition_A(sA))
    tCrC = thr_mma.make_fragment_C(thr_mma.partition_C(gC))

    # Cooperative copy / TMA + MMA execution
    ...

@cute.jit
def launch(mA: cute.Tensor, mB: cute.Tensor, mC: cute.Tensor):
    smem_layout = cute.make_composed_layout(
        cute.make_swizzle(3, 3, 3), 0, cute.make_layout((64, 64), stride=(64, 1))
    )
    tiled_mma = cute.nvgpu.warp.make_tiled_mma(...)
    copy_and_mma_kernel(mA, mB, mC, tiled_mma, smem_layout).launch(
        grid=(mA.shape[0] // 64, mB.shape[1] // 64, 1),
        block=(128, 1, 1),
    )
```

## Choosing the Right Layer

- **Use Triton** when the kernel is memory-bound (RMSNorm, LayerNorm, RoPE, fused activations, quantization) or standard GEMM/attention where compiler-selected layouts already reach >85% of roofline.
- **Move to CuTe-DSL** when profiling shows `convert_layout` SMEM bounces in Triton TTGIR, or when you need explicit Hopper/Blackwell features (`WGMMA`, `TMA` multicast, `setmaxnreg`, warp specialization, or Blackwell `tcgen05.mma` + TMEM) with fast Python iteration.
- **Drop to CUTLASS C++** when integrating into a pure C++ serving binary without a Python runtime, or when extending existing CUTLASS 3.x/4.x collective mainloops.

For concrete Hopper and Blackwell CuTe-DSL implementations, see [Beating cuBLAS on an H100](02-beating-cublas-on-h100.md) and [Blackwell GEMM in CuTe-DSL](05b-blackwell-gemm-in-cute-dsl.md).
