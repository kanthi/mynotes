---
title: 'Chapter 12: GPU Programming and Heterogeneous Computing'
---

# Chapter 12: GPU Programming and Heterogeneous Computing

Writing high-performance GPU kernels traditionally meant leaving your host language behind for vendor-locked CUDA C++ or HIP. Because Mojo compiles directly through MLIR to PTX (NVIDIA), AMDGCN (AMD), and Metal/Apple GPU backends, you write host orchestration and device kernels in the **same language, same file, and same type system**.

![Mojo GPU Execution Model](../../images/diagram-mojo-gpu-execution-model.svg)

## GPU Programming Fundamentals in Mojo

A GPU trades single-thread latency for massive throughput across thousands of lightweight threads organized into a hierarchy:

- **Thread:** Executes one instance of your kernel, identified by `thread_idx.{x,y,z}`.
- **Warp / Wavefront:** A lockstep group of 32 (NVIDIA) or 64 (AMD) threads executing the same instruction.
- **Thread Block:** A group of threads (`block_dim`) sharing fast on-chip **shared memory** and synchronizing with `barrier()`.
- **Grid:** All thread blocks (`grid_dim`) launched for one kernel invocation.

## Writing GPU Kernels with `@gpu.kernel` and `DeviceContext`

A Mojo GPU kernel is a regular Mojo function using `gpu.id` (`block_idx`, `block_dim`, `thread_idx`) launched asynchronously through a `DeviceContext`:

```mojo
from gpu import block_idx, block_dim, thread_idx
from gpu.host import DeviceContext
from math import ceildiv

fn vector_add_kernel(
    out: UnsafePointer[Float32],
    lhs: UnsafePointer[Float32],
    rhs: UnsafePointer[Float32],
    n: Int,
):
    var idx = Int(block_idx.x * block_dim.x + thread_idx.x)
    if idx < n:
        out[idx] = lhs[idx] + rhs[idx]
```

Notice the bounds guard `if idx < n:`—grid launches are always rounded up to a multiple of `block_dim` (commonly `128` or `256`), so trailing threads in the final block must exit safely without out-of-bounds writes.

## Device Memory Management

Host CPU RAM and GPU VRAM (HBM) are separate address spaces. `DeviceContext` manages asynchronous buffer allocation, host-to-device (`H2D`) copies, kernel launches, and device-to-host (`D2H`) readbacks on a stream:

```mojo
from gpu.host import DeviceContext
from math import ceildiv

def run_vector_add() raises:
    comptime N = 1_048_576
    comptime BLOCK_SIZE = 256
    comptime GRID_SIZE = ceildiv(N, BLOCK_SIZE)

    var ctx = DeviceContext()

    var h_lhs = ctx.enqueue_create_host_buffer[DType.float32](N)
    var h_rhs = ctx.enqueue_create_host_buffer[DType.float32](N)
    var h_out = ctx.enqueue_create_host_buffer[DType.float32](N)
    ctx.synchronize()

    for i in range(N):
        h_lhs[i] = Float32(i)
        h_rhs[i] = Float32(i) * 0.5

    var d_lhs = ctx.enqueue_create_buffer[DType.float32](N)
    var d_rhs = ctx.enqueue_create_buffer[DType.float32](N)
    var d_out = ctx.enqueue_create_buffer[DType.float32](N)

    ctx.enqueue_copy(dst_buf=d_lhs, src_buf=h_lhs)
    ctx.enqueue_copy(dst_buf=d_rhs, src_buf=h_rhs)

    ctx.enqueue_function[vector_add_kernel](
        d_out.unsafe_ptr(),
        d_lhs.unsafe_ptr(),
        d_rhs.unsafe_ptr(),
        N,
        grid_dim=GRID_SIZE,
        block_dim=BLOCK_SIZE,
    )

    ctx.enqueue_copy(dst_buf=h_out, src_buf=d_out)
    ctx.synchronize()
    print("sample out[10] =", h_out[10])  # Expected: 15.0
```

For multi-dimensional tensors, pair `DeviceBuffer` with **`LayoutTensor`** so strided 2D/3D indexing, tiling, and vectorized loads are checked at compile time instead of hand-calculating `row * stride + col`.

## The MAX Accelerator Library

Writing custom kernels from scratch is essential for novel operators (fused rotary embeddings, custom quantization, FlashAttention variants), while Modular's **MAX Accelerator Library** provides production-tuned building blocks:

- **Graph fusion & kernel registration:** Register custom Mojo GPU kernels directly inside MAX computation graphs so the compiler fuses element-wise epilogues (bias, ReLU, GELU) without extra VRAM round-trips.
- **Portable hardware primitives:** High-level abstractions for warp reductions, tensor core MMA (matrix multiply-accumulate), and shared-memory tiling that adapt across NVIDIA, AMD, and Apple GPUs.

## Performance Considerations for GPU Code

1. **Memory coalescing:** Adjacent threads (`thread_idx.x` and `thread_idx.x + 1`) must read adjacent memory addresses so the GPU merges 32 requests into a single cache-line transaction.
2. **Minimize host–device transfers:** PCIe bandwidth is orders of magnitude slower than on-chip HBM. Keep tensors on the GPU across consecutive ops and use pinned host buffers (`enqueue_create_host_buffer`) for transfers.
3. **Avoid warp divergence:** Branches like `if thread_idx.x % 2 == 0:` serialize both halves of a warp; structure masks or branch at warp granularity.
4. **Exploit shared memory & kernel fusion:** Load a tile from global VRAM into shared memory once, compute multiple ops in registers, and write the final result back once.

## Mojo vs CUDA: A Practical Comparison

| Dimension | CUDA C++ | Mojo GPU |
|---|---|---|
| **Hardware portability** | NVIDIA GPUs only | NVIDIA, AMD, and Apple GPUs from one codebase |
| **Metaprogramming** | C++ templates & preprocessor macros | First-class `comptime`, `@parameter`, `LayoutTensor` |
| **Host + device toolchain** | Separate `nvcc` + host C++ compiler + Python bindings | Single `mojo` compiler & unified type system |
| **Ecosystem maturity** | Decades of libraries (cuBLAS, cuDNN, CUTLASS) | Rapidly growing MAX kernels + direct C/Python interop |

## Chapter Summary

- Mojo compiles GPU kernels directly through MLIR, using `DeviceContext` for stream-ordered buffer allocations, copies, and launches.
- Combine `LayoutTensor` with shared-memory tiling and coalesced memory access to saturate GPU memory bandwidth.
- Use MAX Accelerator Library graphs to fuse custom Mojo kernels seamlessly into production AI inference pipelines.
