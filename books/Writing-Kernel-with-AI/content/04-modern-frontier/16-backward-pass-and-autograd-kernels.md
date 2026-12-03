---
title: Backward-Pass Kernels and Autograd Integration
---
# Backward-Pass Kernels and Autograd Integration

![Backward-pass kernels illustrating FlashAttention O(N) log-sum-exp saving and SRAM recomputation alongside torch.library autograd and float64 finite-difference verification](../../images/diagram-backward-autograd-kernels.svg)

Writing a fast forward kernel solves only half of a training workload. In reverse-mode automatic differentiation, the backward pass typically consumes $2\times$ to $2.5\times$ the FLOPs of the forward pass and introduces two structural hazards absent from inference: **activation memory blowup** when intermediate tensors are saved for backward, and **write-contention reductions** when many output elements depend on a shared input.

## Reverse-Mode AD and Activation Recomputation

For a differentiable operator $Y = f(X)$ with scalar loss $\mathcal{L}$, reverse-mode AD computes the Vector-Jacobian Product (VJP):

$$\nabla_X \mathcal{L} = \left(\frac{\partial Y}{\partial X}\right)^T \nabla_Y \mathcal{L} = J_f(X)^T dY$$

In standard attention, $Y = \text{softmax}\!\left(\frac{QK^T}{\sqrt{d}}\right)V$ has $Q, K, V \in \mathbb{R}^{N \times d}$. Materializing the attention probability matrix $P \in \mathbb{R}^{N \times N}$ for backward requires $O(N^2)$ HBM storage per head—for $N = 32{,}768$ in `bf16` across 32 heads, $P$ alone consumes $64\text{ GB}$ per layer.

FlashAttention avoids storing $P$ by saving only the per-row log-sum-exp vector $L \in \mathbb{R}^{N}$ from the forward pass:

$$L_i = m_i + \log\left(\sum_{j=1}^N \exp(S_{ij} - m_i)\right), \qquad S_{ij} = \frac{Q_i K_j^T}{\sqrt{d}}$$

This reduces saved activation memory from $O(N^2)$ to $O(N)$ ($64\text{ KB}$ per head instead of $2\text{ GB}$ at $N=32{,}768$). During the backward pass, each tile of $P_{ij}$ is recomputed on-the-fly in SRAM directly from $Q_i$, $K_j$, and $L_i$:

$$P_{ij} = \exp(S_{ij} - L_i)$$

### Exact FlashAttention Backward Equations

Given upstream gradient $dO = \nabla_O \mathcal{L} \in \mathbb{R}^{N \times d}$ and forward outputs $O, L$:

1. **Value gradient ($dV$):**
   $$dV = P^T dO \implies dV_j = \sum_{i} P_{ij} \, dO_i$$
2. **Probability gradient ($dP$):**
   $$dP = dO \, V^T \implies dP_{ij} = dO_i \, V_j^T$$
3. **Softmax Jacobian-vector product ($dS$):**
   Since $\frac{\partial P_{ij}}{\partial S_{ik}} = P_{ij}(\delta_{jk} - P_{ik})$, summing over $k$ yields:
   $$dS_{ij} = P_{ij} \left(dP_{ij} - \sum_{k=1}^N P_{ik} \, dP_{ik}\right) = P_{ij} (dP_{ij} - D_i)$$
   where the scalar per-row correction term $D_i$ simplifies algebraically to:
   $$D_i = \sum_{k=1}^N P_{ik} (dO_i V_k^T) = dO_i \left(\sum_{k=1}^N P_{ik} V_k\right)^T = \sum_{r=1}^d dO_{ir} O_{ir}$$
   Computing $D = \text{rowsum}(dO \odot O)$ in a lightweight pre-pass kernel eliminates a second pass over $K$ and $V$.
4. **Query and Key gradients ($dQ, dK$):**
   $$dQ_i = \frac{1}{\sqrt{d}} \sum_{j} dS_{ij} K_j, \qquad dK_j = \frac{1}{\sqrt{d}} \sum_{i} dS_{ij} Q_i$$

## Outer-Loop Scheduling and Atomic Contention

The FlashAttention backward kernel computes three output tensors ($dQ$, $dK$, $dV$) from one shared inner loop over $(Q_i, K_j)$ blocks:

- **Option A ($K,V$-outer, $Q$-inner):** Each thread block owns a tile $(K_j, V_j)$ in registers/SRAM and sweeps over all $Q_i, dO_i$ blocks.
  - $dK_j$ and $dV_j$ are accumulated purely in registers and written once to HBM (zero atomics).
  - $dQ_i$ is updated across multiple $K_j$ thread blocks, requiring `atomicAdd` into HBM $dQ$. Because `atomicAdd` order across thread blocks is non-deterministic, $dQ$ exhibits bitwise run-to-run variance.
- **Option B ($Q$-outer, $K,V$-inner) or Two-Pass Deterministic Split:**
  - Running a dedicated $Q$-outer pass for $dQ$ and a $K,V$-outer pass for $(dK, dV)$ eliminates all `atomicAdd` calls at the cost of recomputing $P_{ij}$ twice.
  - Alternatively, accumulating $dQ$ partial tiles into a deterministic workspace of size $O(\text{num\_kv\_blocks} \times N \times d)$ and reducing in fixed block order preserves single-pass $P_{ij}$ recomputation with bitwise reproducibility.

> [!IMPORTANT]
> Always accumulate `atomicAdd` reductions for `dQ` (or any shared backward gradient) into an `fp32` buffer, never `fp16` or `bf16`. Hardware `atomicAdd` on `bf16` performs read-modify-write rounding on every single tile update, causing catastrophic gradient drift on long sequences. Cast `dQ` back to `bf16`/`fp16` only after the reduction completes.

## Integrating Custom Kernels with `torch.library` and `torch.compile`

Legacy `torch.autograd.Function` subclasses behave as opaque Python barriers to `torch.compile` (TorchDynamo / AOTAutograd), forcing graph breaks that prevent epilogue fusion and CUDA Graph capture. In PyTorch 2.4+, custom CUDA and Triton kernels must be registered through `torch.library.custom_op` with three components:

1. **`@torch.library.custom_op`:** Defines the forward schema and dispatches to the kernel.
2. **`@op.register_fake`:** Computes output shapes, dtypes, and devices symbolically using meta/fake tensors without touching GPU memory.
3. **`@op.register_autograd`:** Connects `setup_context` (saving tensors for backward) and the backward function (which itself can call a second `custom_op`).

```python
import torch
import triton
import triton.language as tl

@triton.jit
def _scaled_silu_fwd_kernel(x_ptr, out_ptr, scale, n_elements, BLOCK: tl.constexpr):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < n_elements
    x = tl.load(x_ptr + offs, mask=mask, other=0.0).to(tl.float32)
    sig = tl.sigmoid(scale * x)
    tl.store(out_ptr + offs, x * sig, mask=mask)

@triton.jit
def _scaled_silu_bwd_kernel(
    x_ptr, dy_ptr, dx_ptr, scale, n_elements, BLOCK: tl.constexpr
):
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    mask = offs < n_elements
    x = tl.load(x_ptr + offs, mask=mask, other=0.0).to(tl.float32)
    dy = tl.load(dy_ptr + offs, mask=mask, other=0.0).to(tl.float32)
    sig = tl.sigmoid(scale * x)
    # d/dx [x * sigmoid(s*x)] = sigmoid(s*x) * (1 + s*x * (1 - sigmoid(s*x)))
    dx = dy * sig * (1.0 + scale * x * (1.0 - sig))
    tl.store(dx_ptr + offs, dx, mask=mask)

@torch.library.custom_op("mykernels::scaled_silu", mutates_args=())
def scaled_silu(x: torch.Tensor, scale: float = 1.0) -> torch.Tensor:
    out = torch.empty_like(x)
    n = x.numel()
    grid = (triton.cdiv(n, 1024),)
    _scaled_silu_fwd_kernel[grid](x, out, scale, n, BLOCK=1024)
    return out

@scaled_silu.register_fake
def _(x: torch.Tensor, scale: float = 1.0) -> torch.Tensor:
    return torch.empty_like(x)

@torch.library.custom_op("mykernels::scaled_silu_bwd", mutates_args=())
def scaled_silu_bwd(x: torch.Tensor, dy: torch.Tensor, scale: float) -> torch.Tensor:
    dx = torch.empty_like(x)
    n = x.numel()
    grid = (triton.cdiv(n, 1024),)
    _scaled_silu_bwd_kernel[grid](x, dy, dx, scale, n, BLOCK=1024)
    return dx

@scaled_silu_bwd.register_fake
def _(x: torch.Tensor, dy: torch.Tensor, scale: float) -> torch.Tensor:
    return torch.empty_like(x)

def _setup_context(ctx, inputs, output):
    x, scale = inputs
    ctx.save_for_backward(x)
    ctx.scale = scale

def _backward(ctx, dy):
    (x,) = ctx.saved_tensors
    dx = scaled_silu_bwd(x, dy.contiguous(), ctx.scale)
    return dx, None  # None for non-tensor `scale`

scaled_silu.register_autograd(_backward, setup_context=_setup_context)
```

With both forward and backward registered as `custom_op`s, `torch.compile(fn, fullgraph=True)` traces through both passes seamlessly, fuses surrounding PyTorch pointwise ops with your kernel boundaries, and captures the entire training step into a CUDA Graph.

> [!TIP]
> Always call `.contiguous()` on incoming upstream gradients `dy` inside `_backward` (or handle arbitrary strides in the kernel). AOTAutograd frequently passes transposed or broadcasted non-contiguous gradient views into backward hooks.

## Numerical Verification with `float64` Finite Differences

Every backward kernel must be verified against two independent references before benchmarking:

1. **Analytical `float64` `gradcheck`:** Perturbs each scalar input element $x_i$ by $\pm \varepsilon$ ($\varepsilon = 10^{-6}$) and checks:
   $$\frac{f(x + \varepsilon e_i) - f(x - \varepsilon e_i)}{2\varepsilon} \approx \left[J_f(x)^T e_{\text{out}}\right]_i$$
   Running `gradcheck` in `float16` or `bfloat16` fails immediately because $\varepsilon = 10^{-6}$ underflows the $2^{-7} \approx 7.8 \times 10^{-3}$ machine epsilon of `bfloat16`. Always support a `float64` path (or cast inputs to `float64` in the reference test) on small shapes (e.g., $B=2, N=17, d=13$—using prime/unaligned dimensions to catch masking bugs).
2. **Directional Derivative Check for Large `bf16`/`fp16` Tensors:** When `gradcheck` is too slow for large shapes ($N = 4096$), draw a random unit direction $v$ and compare the directional finite difference in `float64` against $\langle \nabla_x \mathcal{L}, v \rangle$:

```python
import torch

def verify_autograd():
    # 1. Exact float64 gradcheck on unaligned shape
    x64 = torch.randn(3, 19, device="cuda", dtype=torch.float64, requires_grad=True)
    assert torch.autograd.gradcheck(
        lambda t: scaled_silu(t, 1.7),
        (x64,),
        eps=1e-6,
        atol=1e-5,
        rtol=1e-4,
    )

    # 2. Fullgraph torch.compile check (forward + backward)
    def loss_fn(t):
        return scaled_silu(t, 1.7).pow(2).sum()

    compiled_loss = torch.compile(loss_fn, fullgraph=True)
    x_bf16 = torch.randn(1024, 1024, device="cuda", dtype=torch.bfloat16, requires_grad=True)
    loss = compiled_loss(x_bf16)
    loss.backward()
    assert x_bf16.grad is not None and torch.isfinite(x_bf16.grad).all()
```

Running `torch.library.opcheck(scaled_silu, (x64,))` additionally validates schema compliance, `register_fake` equivalence, and AOTAutograd tracing in a single call.
