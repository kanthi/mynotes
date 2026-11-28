---
title: Backward-Pass Kernels and Autograd Integration
---

# Backward-Pass Kernels and Autograd Integration

## Thesis

Writing a fast forward kernel only solves half of training—and skipping the backward kernel leaves PyTorch falling back to slow, memory-hungry eager ops during `loss.backward()`. **Backward-pass kernels flip the engineering tradeoffs of forward kernels**: instead of caching huge intermediate matrices ($S, P$ in attention or $\mathrm{silu}(a)$ in SwiGLU), you save only compact $O(N)$ statistics (`LSE`, `rstd`), **recompute intermediates inside SRAM**, manage transposed gradient accumulations (`dK`, `dV`, `dW`) without atomic bottlenecks, and wire everything into `torch.library` so `opcheck`, `gradcheck`, and `torch.compile(fullgraph=True)` all pass.

![Backward-pass kernels illustrating FlashAttention O(N) log-sum-exp saving and SRAM recomputation alongside torch.library autograd and float64 finite-difference verification.](../../images/diagram-backward-autograd-kernels.svg)

## Mental model

Three rules govern almost every high-performance backward kernel:

| Principle | Why Forward Differs from Backward | Production Pattern |
| :--- | :--- | :--- |
| **1. Recomputation beats HBM traffic** | Saving `[N, N]` attention scores or `[N, I]` SwiGLU activations explodes activation memory | Save `LSE = m + log(l)` (`[B, H, N]`) or `rstd` (`[M, 1]`), and recompute tiles in SRAM/registers |
| **2. Reduction direction flips** | Forward reduces across `d` or `K`; backward often reduces across `B`/`N` (`dW = dY^T X`, `dK`, `dV`) | Choose outer loop over the **output gradient you want to keep in registers** (`dK, dV` outer loop in FA2 backward) |
| **3. Verify analytically + numerically** | A wrong sign or missing chain-rule term still runs fast and silently corrupts training | Always validate `torch.library.opcheck` + `torch.autograd.gradcheck` in **`float64`** finite differences |

## Worked examples

### 1. FlashAttention backward: recomputation without $O(N^2)$ HBM

In [FlashAttention from Scratch](01-flashattention-from-scratch-fa1-to-fa3.md), forward writes only $O$ and the scalar per-row log-sum-exp $\text{LSE}_i = m_i + \log(l_i)$ to HBM. During backward, given incoming gradient $dO$, we need $dQ, dK, dV$.

The trick that keeps backward $O(N)$ in HBM memory is precomputing a single $O(N)$ vector $D_i = \text{rowsum}(dO_i \odot O_i)$ (because mathematically $\sum_j P_{ij} dP_{ij} = \text{rowsum}(dO_i \odot O_i)$, letting us compute the softmax Jacobian without storing $P$!):

$$S_{ij} = \frac{Q_i K_j^T}{\sqrt{d}}, \qquad P_{ij} = \exp(S_{ij} - \text{LSE}_i)$$

$$dV_j \mathrel{+}= P_{ij}^T dO_i, \qquad dP_{ij} = dO_i V_j^T, \qquad dS_{ij} = P_{ij} \odot (dP_{ij} - D_i)$$

$$dQ_i \mathrel{+}= \frac{dS_{ij} K_j}{\sqrt{d}}, \qquad dK_j \mathrel{+}= \frac{dS_{ij}^T Q_i}{\sqrt{d}}$$

Notice the **loop-ownership dilemma**:

- If the outer loop iterates over $K_j, V_j$ tiles (each CTA owns one $(K_j, V_j)$ block), **`dK_j` and `dV_j` stay in registers** with zero atomics—but multiple CTAs update the same `dQ_i`, requiring `atomicAdd` into HBM (which is non-deterministic in float32!) or a separate `dQ` pass.
- FlashAttention-2/3 uses the outer-$K,V$ loop with **`atomicAdd` on `dQ`** (or split-accumulates `dQ` in a dedicated buffer and reduces deterministically when [batch-invariance / determinism](12-batch-invariant-kernels.md) is required).
- Even though backward recomputes $QK^T$ and runs **5 matmuls** ($QK^T, P^T dO, dO V^T, dS K, dS^T Q$) versus 2 in forward, keeping everything in SRAM makes backward ~2.5× forward FLOPs while cutting HBM memory by orders of magnitude.

### 2. RMSNorm and SwiGLU backward math

For **RMSNorm**, forward computes $r_i = \left(\frac{1}{D}\sum_{j=1}^D x_{ij}^2 + \epsilon\right)^{-1/2}$ and $y_{ij} = x_{ij} r_i w_j$. Saving just $r \in \mathbb{R}^{M}$ (one `fp32` scalar per row!), backward for row $i$ computes:

$$c_i = \frac{1}{D} \sum_{j=1}^D (dy_{ij} w_j) x_{ij}, \qquad dx_{ij} = r_i \left(dy_{ij} w_j - r_i^2 c_i x_{ij}\right), \qquad dw_j = \sum_{i=1}^M dy_{ij} x_{ij} r_i$$

For **SwiGLU**, forward computes $a = x W_{\text{gate}}$, $b = x W_{\text{up}}$, $h = \text{silu}(a) \odot b$ where $\text{silu}(a) = a\,\sigma(a)$. Fusing the backward activation avoids storing $\text{silu}(a)$ and $\sigma(a)$ in HBM—saving only $(a, b)$ or recomputing from $a, b$:

$$\sigma = \frac{1}{1 + e^{-a}}, \qquad \text{silu}'(a) = \sigma (1 + a(1 - \sigma)), \qquad da = dh \odot b \odot \text{silu}'(a), \qquad db = dh \odot a\sigma$$

### 3. Runnable `torch.library` backward + `opcheck` + finite-diff `gradcheck`

Never trust hand-derived backward equations by eye. The self-contained script below registers a fused **RMSNorm** forward + backward pair using `torch.library.custom_op` and `register_autograd` (as introduced in [From Kernel to Operator](03b-pytorch-custom-ops-for-kernels.md)), verifies the PyTorch dispatcher contract with `opcheck`, validates exact analytical gradients against central finite differences in `float64` with `gradcheck`, and compiles cleanly with `torch.compile(fullgraph=True)`.

```python
# fused_rmsnorm_autograd.py — Custom RMSNorm fwd+bwd registered via torch.library + gradcheck
import torch


@torch.library.custom_op("book_ops::rmsnorm_fwd", mutates_args=())
def rmsnorm_fwd(x: torch.Tensor, weight: torch.Tensor, eps: float = 1e-6) -> tuple[torch.Tensor, torch.Tensor]:
    x_fp32 = x.float()
    rstd = torch.rsqrt(x_fp32.pow(2).mean(dim=-1, keepdim=True) + eps)
    y = (x_fp32 * rstd * weight.float()).to(x.dtype)
    return y, rstd


@rmsnorm_fwd.register_fake
def _(x: torch.Tensor, weight: torch.Tensor, eps: float = 1e-6) -> tuple[torch.Tensor, torch.Tensor]:
    rstd_shape = (*x.shape[:-1], 1)
    return torch.empty_like(x), x.new_empty(rstd_shape, dtype=torch.float32)


@torch.library.custom_op("book_ops::rmsnorm_bwd", mutates_args=())
def rmsnorm_bwd(
    dy: torch.Tensor, x: torch.Tensor, weight: torch.Tensor, rstd: torch.Tensor
) -> tuple[torch.Tensor, torch.Tensor]:
    # Accumulate in float64 if inputs are float64 (for gradcheck), else float32
    acc_dtype = torch.float64 if x.dtype == torch.float64 else torch.float32
    x_f = x.to(acc_dtype)
    dy_f = dy.to(acc_dtype)
    w_f = weight.to(acc_dtype)
    r_f = rstd.to(acc_dtype)

    dy_w = dy_f * w_f
    # Row-wise correction term: (1/D) * sum(dy * w * x)
    c = (dy_w * x_f).mean(dim=-1, keepdim=True)
    dx = r_f * (dy_w - (r_f * r_f) * c * x_f)
    # Parameter gradient reduces across all batch/token dimensions
    reduce_dims = tuple(range(x.ndim - 1))
    dw = (dy_f * x_f * r_f).sum(dim=reduce_dims)
    return dx.to(x.dtype), dw.to(weight.dtype)


@rmsnorm_bwd.register_fake
def _(dy: torch.Tensor, x: torch.Tensor, weight: torch.Tensor, rstd: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    return torch.empty_like(x), torch.empty_like(weight)


def _setup_context(ctx, inputs, output):
    x, weight, _eps = inputs
    _y, rstd = output
    ctx.save_for_backward(x, weight, rstd)


def _backward(ctx, dy, _drstd):
    x, weight, rstd = ctx.saved_tensors
    dx, dw = rmsnorm_bwd(dy, x, weight, rstd)
    return dx, dw, None


rmsnorm_fwd.register_autograd(_backward, setup_context=_setup_context)


def fused_rmsnorm(x: torch.Tensor, weight: torch.Tensor, eps: float = 1e-6) -> torch.Tensor:
    y, _rstd = rmsnorm_fwd(x, weight, eps)
    return y


if __name__ == "__main__":
    torch.manual_seed(0)

    # 1. Finite-difference gradient check (requires float64 for eps=1e-6 precision)
    x64 = torch.randn(4, 16, dtype=torch.float64, requires_grad=True)
    w64 = torch.randn(16, dtype=torch.float64, requires_grad=True)
    assert torch.autograd.gradcheck(fused_rmsnorm, (x64, w64, 1e-6), eps=1e-6, atol=1e-4)
    print("gradcheck (finite differences): PASSED")

    # 2. Dispatcher, fake-tensor, and AOTAutograd contract check
    x32 = torch.randn(4, 16, dtype=torch.float32, requires_grad=True)
    w32 = torch.randn(16, dtype=torch.float32, requires_grad=True)
    torch.library.opcheck(rmsnorm_fwd, (x32, w32, 1e-6))
    print("torch.library.opcheck: PASSED")

    # 3. Full-graph torch.compile check (forward + backward)
    compiled_fn = torch.compile(lambda a, b: fused_rmsnorm(a, b).pow(2).sum(), fullgraph=True)
    loss = compiled_fn(x32, w32)
    loss.backward()
    print("torch.compile(fullgraph=True) fwd+bwd: PASSED | dx norm =", x32.grad.norm().item())
```

### 4. How `rmsnorm_bwd` maps to a GPU Triton / CUDA kernel

Notice how `dx` and `dw` in `rmsnorm_bwd` have different parallelism:

- **`dx` is embarrassing across rows:** One CTA (or warp) per row reads `x[row]`, `dy[row]`, `rstd[row]`, computes `c` in registers via warp shuffle / `tl.sum`, and writes `dx[row]` once—no cross-CTA synchronization!
- **`dw` reduces across all $M$ rows:** Directly running `atomicAdd` per token into `dw[N]` creates $M$-way contention on the same $N$ cache lines. Production backward kernels (Triton/Liger/Apex) **tile `dw` per SM into a partial buffer `[num_programs, N]`** in `fp32` during the `dx` pass, then launch a tiny final reduction kernel across `num_programs` (typically $\le 128$ rows) to sum `dw` cleanly and deterministically.

## Trap

**Testing `gradcheck` in `float32` / `bfloat16` or forgetting `opcheck` on the backward op.**

1. **Finite-difference precision trap:** Running `torch.autograd.gradcheck` on `fp32` or `bf16` tensors fails even for mathematically exact kernels because central differences $\frac{f(x+\epsilon) - f(x-\epsilon)}{2\epsilon}$ suffer catastrophic cancellation at $\epsilon = 10^{-6}$. Always check analytical derivatives in **`float64`** (`gradcheck`), then check `bf16`/`fp16` outputs against the `float64` reference (`max_err`, cosine similarity).
2. **Missing `register_fake` on the backward op:** Even if `rmsnorm_fwd` has a fake kernel, `torch.compile` traces *both* forward and backward graphs via AOTAutograd. If `rmsnorm_bwd` lacks `register_fake`, `fullgraph=True` fails during backward tracing.

## Boring rule

Every custom backward kernel ships with **three non-negotiable gates**:

1. `torch.autograd.gradcheck` in `float64` (proving the math has zero missing terms or sign errors).
2. `torch.library.opcheck` on **both** forward and backward custom ops (proving `torch.compile` / AOTAutograd safety).
3. **Zero HBM atomics on parameter gradients (`dW`)** inside the main row loop when $M \gg 128$: accumulate per-CTA partials in `fp32` and reduce once at the end.

## Try this

1. Run `fused_rmsnorm_autograd.py` on CPU and verify `gradcheck`, `opcheck`, and `torch.compile(fullgraph=True)` all pass.
2. Extend `fused_rmsnorm_autograd.py` to implement a fused **SwiGLU** (`silu(a) * b`) forward + backward custom op and verify it with `torch.autograd.gradcheck`.
3. Look back at [Fused linear cross-entropy](14-fused-linear-cross-entropy.md) and compare how it computes `(dh, dW)` during `forward` vs. FlashAttention recomputing `(S, P)` inside `backward`.

## Sources

- [PyTorch Custom Operators & Autograd Guide (`torch.library`)](https://pytorch.org/tutorials/advanced/custom_ops_landing_page.html)
- [FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning](https://arxiv.org/abs/2307.08691)
- [Liger Kernel: Efficient Triton Kernels for LLM Training](https://github.com/linkedin/Liger-Kernel)
- [From Kernel to Operator: Making a Hand-Written Kernel a Real PyTorch Op](03b-pytorch-custom-ops-for-kernels.md)
