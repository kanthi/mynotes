---
title: 'TileLang: Pythonic DSL for GPU kernels on TVM'
---

# TileLang: Pythonic DSL for GPU kernels on TVM

GPU kernel DSLs sit along a spectrum of control versus compiler automation. Triton exposes block-level `tl.dot` and `tl.load` operations while hiding shared-memory allocation, layout swizzling, and warp specialization inside compiler passes. CUTLASS and CuTe expose every hardware instruction (`cp.async`, `tma.load`, `wgmma`, `mbarrier`) directly in C++ templates or Python bindings. **TileLang**, built on top of TVM's TensorIR (TIR) lowering infrastructure, occupies the middle ground: a Pythonic tile-level DSL where authors explicitly declare memory-tier buffers (`shared`, `fragment`, `local`) and software-pipelined loops, while the compiler automates layout inference, bank-conflict-free swizzling, and target-specific instruction selection across NVIDIA CUDA, AMD HIP, and Apple Metal.

## Memory Hierarchy and Tile Primitives

Every TileLang kernel is a Python function decorated with `@tilelang.jit` that constructs a TVM `PrimFunc` using the `tilelang.language` (`T`) module. Unlike SIMT CUDA where every thread computes scalar indices, TileLang operates on *tile buffers* across three explicit memory tiers:

1. **Global memory (`T.Tensor`)**: Kernel arguments with symbolic or static shapes and dtypes (`float16`, `bfloat16`, `float8_e4m3`, `int8`, `float32`).
2. **Shared memory (`T.alloc_shared`)**: On-chip SMEM/LDS buffers shared across all threads in a CTA.
3. **Register fragments (`T.alloc_fragment`)**: Distributed register arrays partitioned across threads according to the target hardware's MMA/WGMMA or MFMA fragment layout.

The `T.Kernel(grid_x, grid_y, threads=128)` context manager binds block indices `(bx, by)` and configures the CTA thread count. Data movement and matrix math use high-level tile intrinsics:

- `T.copy(src, dst)`: Lowers to vectorized global-to-shared `cp.async` on Ampere (SM80), TMA bulk async copies on Hopper (SM90), or `ldmatrix`/`stmatrix` between shared memory and register fragments.
- `T.gemm(A_shared, B_shared, C_frag, transpose_B=False)`: Lowers to `mma.sync` (SM80), `wgmma.mma_async` (SM90), or `v_mfma` (AMD CDNA3) depending on the compilation target.
- `T.reduce_max`, `T.reduce_sum`, `T.clear`: Parallel intra-CTA reductions and register initialization.

## Software Pipelining with `T.Pipelined`

Achieving peak Tensor Core utilization requires overlapping global-to-shared data transfers with Tensor Core execution so memory latency is hidden behind arithmetic. In raw CUDA, this requires manually managing multi-stage circular buffers, `cp.async.commit_group` / `wait_group`, or Hopper `mbarrier` phase-parity bits.

In TileLang, wrapping the reduction loop in `T.Pipelined(K_tiles, num_stages=3)` delegates pipeline scheduling to TVM's `InjectSoftwarePipeline` pass:

```python
import tilelang
import tilelang.language as T


@tilelang.jit(out_idx=[-1])
def matmul_relu(M: int, N: int, K: int, block_M: int = 128, block_N: int = 128, block_K: int = 32):
    @T.prim_func
    def kernel(
        A: T.Tensor((M, K), "float16"),
        B: T.Tensor((K, N), "float16"),
        C: T.Tensor((M, N), "float16"),
    ):
        with T.Kernel(T.ceildiv(N, block_N), T.ceildiv(M, block_M), threads=128) as (bx, by):
            A_shared = T.alloc_shared((block_M, block_K), "float16")
            B_shared = T.alloc_shared((block_K, block_N), "float16")
            C_local = T.alloc_fragment((block_M, block_N), "float32")

            T.clear(C_local)

            for k in T.Pipelined(T.ceildiv(K, block_K), num_stages=3):
                T.copy(A[by * block_M, k * block_K], A_shared)
                T.copy(B[k * block_K, bx * block_N], B_shared)
                T.gemm(A_shared, B_shared, C_local)

            # Epilogue in register fragment before storing to global memory
            for i, j in T.Parallel(block_M, block_N):
                C_local[i, j] = T.max(C_local[i, j], 0.0)

            T.copy(C_local, C[by * block_M, bx * block_N])

    return kernel
```

During lowering, TVM performs three transformations on `T.Pipelined`:

1. **Buffer expansion**: `A_shared` and `B_shared` are expanded by `num_stages` along a stage axis `(3, block_M, block_K)` in shared memory.
2. **Prologue / steady-state / epilogue splitting**: Stages $0$ and $1$ are prefetched in the prologue; the steady-state loop issues `T.copy` for stage $k + 2$ while `T.gemm` consumes stage $k$.
3. **Barrier insertion**: On SM80, `cp.async.wait_group<num_stages - 2>` and `__syncthreads()` are inserted automatically; on SM90, `mbarrier.arrive` and `mbarrier.try_wait` are emitted for TMA + WGMMA warp-group synchronization.

> [!IMPORTANT]
> Check shared-memory capacity before raising `num_stages`. For `(block_M, block_N, block_K) = (128, 128, 32)` in `float16`, each stage consumes $(128 \cdot 32 + 32 \cdot 128) \times 2\text{ B} = 16\text{ KB}$. With `num_stages=3`, SMEM usage is $48\text{ KB}$; with `num_stages=4` on `block_K=64`, SMEM jumps to $128\text{ KB}$, which fits on H100 ($228\text{ KB}$) but fails to launch on MI300X ($64\text{ KB}$ LDS).

## Layout Inference and Bank-Conflict-Free Swizzling

Shared memory on NVIDIA GPUs is organized into 32 banks of 4-byte words. A naive row-major `A_shared` of shape `(128, 64)` in `float16` has stride $64 \times 2 = 128$ bytes, meaning every row starts on bank 0. When a warp executes `ldmatrix.x4` to load an $8 \times 8$ tile across columns, threads in the same warp access addresses separated by 128 bytes—hitting the exact same bank and causing 8-way or 16-way bank conflicts.

TileLang resolves this through a **Layout Inference pass** (`LayoutInference`) over the TIR AST:

- Every `T.gemm` constrains the fragment layout of `C_local` and the shared-memory layout expected by `ldmatrix` or `wgmma` descriptors (such as GMMA 128-byte swizzle).
- The pass propagates these constraints backward to `A_shared` and `B_shared`, automatically attaching an XOR-swizzled layout function:

$$\text{phys\_col}(r, c) = c \oplus \left(\left(r \bmod S\right) \ll \text{shift}\right)$$

- `T.copy(A[...], A_shared)` and `T.gemm` are both lowered using the same swizzled index map, so the author never writes manual bit-shifts (`row ^ col`) unless overriding via `T.annotate_layout`.

## Fused FlashAttention-Style Kernel in TileLang

TileLang's combination of `T.alloc_shared`, `T.alloc_fragment`, and `T.Parallel` shines in fused attention, where two GEMMs ($S = Q K^\top$ and $O = P V$) bracket an online softmax over register fragments without spilling $S$ or $P$ to HBM or shared memory:

```python
@tilelang.jit(out_idx=[-1])
def flash_attn_fwd(
    B: int, H: int, N: int, D: int,
    block_M: int = 64, block_N: int = 64,
):
    scale = (1.0 / D) ** 0.5 * 1.44269504  # log2(e) for T.exp2

    @T.prim_func
    def kernel(
        Q: T.Tensor((B, H, N, D), "float16"),
        K: T.Tensor((B, H, N, D), "float16"),
        V: T.Tensor((B, H, N, D), "float16"),
        O: T.Tensor((B, H, N, D), "float16"),
    ):
        with T.Kernel(T.ceildiv(N, block_M), H, B, threads=128) as (bx, by, bz):
            Q_s = T.alloc_shared((block_M, D), "float16")
            K_s = T.alloc_shared((block_N, D), "float16")
            V_s = T.alloc_shared((block_N, D), "float16")

            S_acc = T.alloc_fragment((block_M, block_N), "float32")
            P_cast = T.alloc_fragment((block_M, block_N), "float16")
            O_acc = T.alloc_fragment((block_M, D), "float32")
            m_i = T.alloc_fragment((block_M,), "float32")
            l_i = T.alloc_fragment((block_M,), "float32")

            T.copy(Q[bz, by, bx * block_M : (bx + 1) * block_M, :], Q_s)
            T.clear(O_acc)
            T.fill(m_i, -T.infinity("float32"))
            T.fill(l_i, 0.0)

            for k in T.Pipelined(T.ceildiv(N, block_N), num_stages=2):
                T.copy(K[bz, by, k * block_N : (k + 1) * block_N, :], K_s)
                T.clear(S_acc)
                T.gemm(Q_s, K_s, S_acc, transpose_B=True)

                # Online softmax in register fragments
                m_prev = T.alloc_fragment((block_M,), "float32")
                T.copy(m_i, m_prev)
                T.reduce_max(S_acc, m_i, dim=1, clear=False)

                for i in T.Parallel(block_M):
                    alpha = T.exp2((m_prev[i] - m_i[i]) * scale)
                    l_i[i] *= alpha
                    for d in T.serial(D):
                        O_acc[i, d] *= alpha

                for i, j in T.Parallel(block_M, block_N):
                    P_val = T.exp2((S_acc[i, j] - m_i[i]) * scale)
                    P_cast[i, j] = P_val

                l_curr = T.alloc_fragment((block_M,), "float32")
                T.reduce_sum(P_cast, l_curr, dim=1)
                for i in T.Parallel(block_M):
                    l_i[i] += l_curr[i]

                T.copy(V[bz, by, k * block_N : (k + 1) * block_N, :], V_s)
                T.gemm(P_cast, V_s, O_acc)

            for i, d in T.Parallel(block_M, D):
                O_acc[i, d] /= l_i[i]
            T.copy(O_acc, O[bz, by, bx * block_M : (bx + 1) * block_M, :])

    return kernel
```

Notice how `S_acc` and `P_cast` remain purely in `T.alloc_fragment` (registers), while `K_s` and `V_s` stream through shared memory under `T.Pipelined`. Replacing `T.gemm` with `transpose_B=True` on $K_s$ lets `Q_s` and `K_s` share identical row-major global layouts without a pre-transpose kernel.

## Auto-Tuning and Ecosystem Trade-Offs

TileLang provides `@tilelang.autotune(configs=..., warmup=10, rep=20)` to sweep `(block_M, block_N, block_K, num_stages, threads)` and cache the fastest compiled binary per problem shape and target GPU.

| Dimension | Triton | TileLang | CuTe DSL / CUTLASS |
| :--- | :--- | :--- | :--- |
| **Memory control** | Implicit (compiler-managed SMEM) | Explicit (`alloc_shared`, `alloc_fragment`) | Explicit (layout algebra + barriers) |
| **Pipelining** | `num_stages` hint | Explicit `T.Pipelined` loop | Manual circular barriers / warp specialization |
| **Bank swizzling** | Automatic | Automatic via `LayoutInference` + override | Explicit `Swizzle<B, M, S>` |
| **Cross-vendor** | CUDA, ROCm | CUDA, ROCm, Metal (via TVM) | NVIDIA CUDA only |
| **Best use case** | Fused elementwise, reductions, portable GEMM | Custom GEMM/Attention with explicit SMEM reuse | Maximum Hopper/Blackwell peak (>95% SOL) |

For workloads where Triton's compiler heuristics fail to infer an optimal shared-memory reuse schedule—such as multi-GEMM fusions, custom FP4/FP8 dequantization layouts, or non-standard attention masks—TileLang gives Python-level ergonomics with explicit memory-tier visibility.
