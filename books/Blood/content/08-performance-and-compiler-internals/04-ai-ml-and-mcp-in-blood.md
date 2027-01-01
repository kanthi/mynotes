# AI, Machine Learning & MCP Servers in Blood

Blood's zero-GC memory layout, explicit effect boundaries, and fast native compilation make it a strong fit for both small self-contained machine-learning experiments and local-first AI agent tooling.

## Single-File Neural Networks (`MicroGPT` Pattern)

Community projects like **MicroGPT** demonstrate that a complete character-level transformer—forward pass, autograd/backpropagation, Adam optimizer, and autoregressive name sampling—can live in a single Blood file (`src/microgpt.blood`) with zero external ML frameworks.

When implementing or porting a small neural network in Blood, verify **numerical correctness** before chasing throughput:

1. **Finite-difference gradient checks:** Perturb each weight $w_i$ by $\pm\epsilon$ (for example, $\epsilon = 10^{-5}$) and assert that the analytical gradient $\partial L / \partial w_i$ matches the central difference:
   $$\frac{L(w_i + \epsilon) - L(w_i - \epsilon)}{2\epsilon}$$
2. **Training-vs-inference logit parity:** Run the same prompt through the batched training forward pass and the incremental KV-cached decoder step, and assert that both produce identical logits (within floating-point tolerance).
3. **Know your context window:** Toy single-file models often fix a small context window (such as 16 characters); validate input length assumptions explicitly so longer training lines do not silently truncate without notice.

```blood
fn central_diff(f_plus: f64, f_minus: f64, eps: f64) -> f64 {
    (f_plus - f_minus) / (2.0 * eps)
}

test "finite difference checks analytical derivative of x^2 at x = 3" {
    let x = 3.0
    let eps = 1e-5
    let approx = central_diff((x + eps) * (x + eps), (x - eps) * (x - eps), eps)
    let exact = 2.0 * x
    assert (approx - exact).abs() < 1e-7
}
```

## GPU Compute Bindings

For workloads that outgrow CPU loops, Blood's ecosystem includes platform-specific GPU compute bindings alongside `std.SoA` data layouts:

- **`blood-metal`:** Dispatches Apple Metal compute shaders on Apple silicon Macs.
- **`blood-kernels`:** Launches NVIDIA GPU kernels from Blood on Linux/CUDA hosts.
- **Data preparation:** Pair compute kernels with `math` (vectors/matrices), `arrow` (columnar batches), and `@budget` checks on host-side preprocessing so data loading does not bottleneck the GPU.

## Building Model Context Protocol (`mcp`) Servers

Blood ships an official **`mcp`** package (`blood pkg add mcp`) for implementing Model Context Protocol servers over `stdio` or HTTP/JSON-RPC (`jsonrpc`).

Why Blood's capability model pairs naturally with MCP servers:

- **Least-privilege tool handlers:** Each MCP tool function declares only the `needs { ... }` services it requires—for example, a read-only search tool declares `needs { std.sys.Fs }` or a scoped `SearchIndex` service without network or process-spawning access.
- **Deterministic tool testing:** Test your MCP request/response handlers with `MemFs` and `Stdio.Capture` under `blood test` without spawning an LLM session or touching real files.
- **Fast cold starts:** Native Blood binaries start in milliseconds, making `stdio` MCP tools responsive inside Claude Code, Cursor, or custom agent harnesses.
