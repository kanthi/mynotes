---
title: 'From Kernel to Operator: Making a Hand-Written Kernel a Real PyTorch Op'
---

# From Kernel to Operator: Making a Hand-Written Kernel a Real PyTorch Op

A hand-written CUDA or Triton kernel wrapped in a plain Python function works in eager mode, but breaks modern PyTorch 2.x execution stacks: `torch.compile` (TorchDynamo) hits a graph break, `torch.export` and `AOTInductor` fail to trace opaque C++ calls, `autograd` cannot differentiate through it, and `CUDA Graphs` can crash if the launcher allocates workspace memory or synchronizes on the default stream.

Turning a kernel into a first-class PyTorch operator requires registering it with **`torch.library`** so PyTorch's dispatcher, `FakeTensor` tracer, and `AOTAutograd` engine understand its schema, shapes, and derivatives.

![A kernel launcher called as a plain function versus the same kernel registered as a PyTorch operator](../../images/diagram-pytorch-custom-ops.svg)

## The Four Contracts of a PyTorch Custom Operator

In PyTorch 2.4+, `torch.library` provides a unified registration API for both Python-wrapped kernels (Triton, CuTe-DSL) and C++/CUDA extensions:

1. **Schema & Alias Analysis**: Declares exact argument types, return types, and whether any input tensor is mutated in-place (e.g., `Tensor(a!)`). Without accurate mutability annotations, `torch.compile` can reorder or eliminate reads/writes.
2. **Device Dispatch (`CUDA` / `CPU`)**: Runs the actual kernel on `at::cuda::getCurrentCUDAStream()` (C++) or PyTorch's active stream (Python), guarded by device and contiguity checks.
3. **FakeTensor (`register_fake`)**: Computes output shapes, dtypes, and strides using `Meta` tensors—with **zero GPU allocation or kernel launches**—so `torch.compile` and `torch.export` can trace the entire model graph.
4. **Autograd (`register_autograd`)**: Splits `setup_context` (saving tensors for backward) from `backward` so `AOTAutograd` can trace both forward and backward passes into a single compiled graph.

## Registering a Triton or CuTe-DSL Kernel in Python

For kernels launched from Python (such as `@triton.jit` or `@cute.jit`), `@torch.library.custom_op` generates the schema automatically from Python type annotations:

```python
import torch
import triton
import triton.language as tl

@triton.jit
def _scaled_silu_fwd_kernel(x_ptr, w_ptr, out_ptr, n, BLOCK: tl.constexpr):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < n
    x = tl.load(x_ptr + offs, mask=mask, other=0.0).to(tl.float32)
    w = tl.load(w_ptr + offs, mask=mask, other=0.0).to(tl.float32)
    out = (x * tl.sigmoid(x)) * w
    tl.store(out_ptr + offs, out, mask=mask)

@torch.library.custom_op("myops::scaled_silu", mutates_args=())
def scaled_silu(x: torch.Tensor, w: torch.Tensor) -> torch.Tensor:
    assert x.is_cuda and w.is_cuda
    x_c = x.contiguous()
    w_c = w.contiguous()
    out = torch.empty_like(x_c)
    n = x_c.numel()
    grid = lambda meta: (triton.cdiv(n, meta["BLOCK"]),)
    _scaled_silu_fwd_kernel[grid](x_c, w_c, out, n, BLOCK=1024)
    return out

@scaled_silu.register_fake
def _(x: torch.Tensor, w: torch.Tensor) -> torch.Tensor:
    torch._check(x.shape == w.shape)
    torch._check(x.dtype == w.dtype)
    torch._check(x.device == w.device)
    return torch.empty_like(x)
```

> [!WARNING]
> Inside `register_fake`, never inspect tensor data values (`.item()`, `.nonzero()`) or call `.cuda()`. Use `torch._check(...)` instead of Python `assert` so symbolic shapes (`SymInt`) validate cleanly during dynamic-shape compilation.

### Adding Autograd Without Breaking `torch.compile`

Register `setup_context` and `backward` via `.register_autograd(...)` rather than subclassing `torch.autograd.Function` directly around the custom op:

```python
def _setup_context(ctx, inputs, output):
    x, w = inputs
    ctx.save_for_backward(x, w)

def _backward(ctx, grad_out: torch.Tensor):
    x, w = ctx.saved_tensors
    sig = torch.sigmoid(x.float())
    silu_grad = sig * (1.0 + x.float() * (1.0 - sig))
    grad_x = (grad_out.float() * w.float() * silu_grad).to(x.dtype)
    grad_w = (grad_out.float() * (x.float() * sig)).to(w.dtype)
    return grad_x, grad_w

scaled_silu.register_autograd(_backward, setup_context=_setup_context)
```

## Registering a C++/CUDA Extension

When wrapping a `.cu` kernel, register the schema and `CUDA` implementation in C++ using `TORCH_LIBRARY` and `TORCH_LIBRARY_IMPL`. Always acquire the device guard and PyTorch's current CUDA stream—never launch on the default stream `0`, which breaks [CUDA Graphs](../03-attention-and-profiling/01c-cuda-graphs-capture-replay.md) and multi-stream overlap.

```cpp
#include <torch/library.h>
#include <c10/cuda/CUDAGuard.h>
#include <ATen/cuda/CUDAContext.h>

void launch_fused_rmsnorm_cuda(
    const void* x, const void* weight, void* out,
    int64_t rows, int64_t cols, float eps, cudaStream_t stream);

at::Tensor fused_rmsnorm_cuda(
    const at::Tensor& x, const at::Tensor& weight, double eps)
{
    TORCH_CHECK(x.is_cuda() && weight.is_cuda(), "Inputs must be CUDA tensors");
    TORCH_CHECK(x.is_contiguous() && weight.is_contiguous(), "Inputs must be contiguous");
    TORCH_CHECK(x.dim() == 2 && weight.dim() == 1, "Expected 2D x and 1D weight");
    TORCH_CHECK(x.size(1) == weight.size(0), "Hidden dim mismatch");

    const at::cuda::OptionalCUDAGuard device_guard(device_of(x));
    cudaStream_t stream = at::cuda::getCurrentCUDAStream();

    auto out = at::empty_like(x);
    launch_fused_rmsnorm_cuda(
        x.data_ptr(), weight.data_ptr(), out.data_ptr(),
        x.size(0), x.size(1), static_cast<float>(eps), stream);
    return out;
}

TORCH_LIBRARY(myops, m) {
    m.def("fused_rmsnorm(Tensor x, Tensor weight, float eps=1e-6) -> Tensor");
}

TORCH_LIBRARY_IMPL(myops, CUDA, m) {
    m.impl("fused_rmsnorm", &fused_rmsnorm_cuda);
}
```

> [!TIP]
> For production wheels distributed across PyTorch minor versions, compile with `Py_LIMITED_API` / `TORCH_STABLE_ABI` (or `torch.utils.cpp_extension.CUDAExtension` with explicit `py_limited_api=True`) and avoid leaking `pybind11` types into `TORCH_LIBRARY` signatures.

## Verifying Compliance with `torch.library.opcheck`

Before benchmarking or deploying a custom op inside `torch.compile`, run `torch.library.opcheck`. It automatically tests schema correctness, `FakeTensor` shape/stride parity, autograd (`gradcheck`), and `AOTAutograd` / `torch.compile` tracing:

```python
x = torch.randn(256, 1024, device="cuda", dtype=torch.bfloat16, requires_grad=True)
w = torch.randn(256, 1024, device="cuda", dtype=torch.bfloat16, requires_grad=True)

# Validates schema, FakeTensor, autograd, and Dynamo/AOTAutograd compatibility
torch.library.opcheck(scaled_silu, (x, w))

# Verify zero graph breaks under torch.compile(fullgraph=True)
compiled_fn = torch.compile(scaled_silu, fullgraph=True)
out = compiled_fn(x, w)
out.sum().backward()
```

If `opcheck` passes and `torch.compile(..., fullgraph=True)` succeeds without graph breaks, the kernel behaves identically to a native `aten::` operator across eager mode, `torch.compile`, `torch.export`, and CUDA Graphs.
