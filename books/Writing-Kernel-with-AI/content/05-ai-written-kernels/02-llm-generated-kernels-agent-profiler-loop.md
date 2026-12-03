---
title: 'LLM-Generated Kernels: The Agent + Profiler Loop'
---

# LLM-Generated Kernels: The Agent + Profiler Loop

Single-shot LLM code generation rarely produces competitive GPU kernels. Even when an LLM emits syntactically valid CUDA, Triton, or CUTLASS CuTe code, the generated kernel typically lands between $5\%$ and $35\%$ of hardware peak because source-level syntax hides microarchitectural bottlenecks: register spills to local memory, shared-memory bank conflicts, uncoalesced global loads, warp divergence, and insufficient asynchronous pipeline depth. Bridging the gap to $80\%+$ of roofline requires wrapping the generator in a **closed-loop Agent + Profiler system** that compiles candidates, enforces strict numerical and anti-reward-hacking gates, collects hardware performance counters, and feeds structured bottleneck diagnostics back into the search.

![Closed-loop autonomous kernel optimization showing specification and hardware constraints fed to an LLM kernel agent, verified against a numerical oracle and anti-reward-hacking sanitizer, profiled with Nsight Compute, and fed back through a candidate archive.](../../images/diagram-agent-profiler-loop.svg)

## Formulating Kernel Synthesis as Constrained Search

A kernel optimization problem is defined by a tuple $(f_{\text{ref}}, \mathcal{D}, H, \epsilon_{\text{abs}}, \epsilon_{\text{rel}})$:

- **$f_{\text{ref}}$**: An executable reference operator (typically PyTorch eager or FP64/FP32 CPU/GPU ground truth).
- **$\mathcal{D}$**: A distribution of input tensor shapes, strides, and data types covering both aligned production shapes and unaligned edge cases.
- **$H$**: Target GPU microarchitecture parameters (SM count $N_{\text{SM}}$, shared memory capacity per SM, 32-bit register file size per SM, L2 cache capacity, HBM bandwidth $\beta_{\text{HBM}}$, and peak Tensor Core throughput $\Pi_{\text{peak}}$).
- **$\epsilon_{\text{abs}}, \epsilon_{\text{rel}}$**: Error tolerances accounting for floating-point non-associativity.

The objective is to find a kernel $k^* \in \mathcal{K}$ that minimizes expected wall-clock latency across $\mathcal{D}$ while satisfying memory-safety and numerical invariants:

$$
k^* = \arg\min_{k \in \mathcal{K}} \mathbb{E}_{x \sim \mathcal{D}}\big[T(k, x)\big] \quad \text{s.t.} \quad \forall x \in \mathcal{D}_{\text{test}},\; \|k(x) - f_{\text{ref}}(x)\|_{\infty} \le \epsilon_{\text{abs}} + \epsilon_{\text{rel}}\|f_{\text{ref}}(x)\|_{\infty}
$$

Because $\mathcal{K}$ is discrete and non-differentiable—spanning tile dimensions $(B_M, B_N, B_K)$, warp layouts, pipeline stages, and instruction selection—gradient-based search does not apply. Instead, an LLM agent acts as a **semantic mutation and crossover operator** over source code, guided by compiler diagnostics and hardware telemetry.

## The Five Stages of the Closed Loop

### 1. Proposal and Mutation

The agent receives the operator specification, hardware descriptor $H$, and a summary of top-performing candidates from the archive. Rather than rewriting from scratch on every iteration, effective loops alternate between:

- **Exploitation (targeted local edits)**: Adjusting tile sizes, inserting `#pragma unroll`, switching `cp.async` stage counts, or adding XOR swizzling to shared-memory indices based on the latest profiler report.
- **Exploration (structural jumps)**: Switching from thread-level SIMT loops to warp-level `wmma`/`mma.sync`, adopting Split-K for small-$M$ regimes, or fusing an epilogue into the mainloop.

### 2. Compilation and Static PTX/SASS Inspection

Before executing a single thread on the GPU, the harness compiles the candidate with debug line info (`-lineinfo` in `nvcc`, or Triton IR/PTX dump) and inspects resource usage via `ptxas -v`:

- **Register count per thread ($R_{\text{thread}}$)**: Determines maximum active warps per SM. On Hopper (65,536 32-bit registers per SM), $R_{\text{thread}} = 128$ caps occupancy at $\lfloor 65536 / (128 \times 32) \rfloor = 16$ warps ($25\%$ of the 64-warp hardware limit).
- **Register spills (`lmem` bytes)**: Any non-zero `spill stores` or `spill loads` indicates that live variables exceeded the per-thread register budget and spilled into thread-local memory (cached in L1/L2/HBM), which destroys Tensor Core utilization.
- **Static shared memory ($S_{\text{block}}$)**: Caps concurrent threadblocks per SM at $\lfloor S_{\text{SM}} / S_{\text{block}} \rfloor$.

> [!IMPORTANT]
> Reject or penalize candidates with non-zero local-memory spills early unless occupancy is intentionally traded off for large register-resident accumulators with verified zero spill traffic.

### 3. Numerical Oracle and Anti-Reward-Hacking Gate

Candidates that compile cleanly enter the correctness and sanitization gate:

1. **Sanitizer pass**: Run a subset of shapes under `compute-sanitizer --tool memcheck,racecheck,synccheck` to catch out-of-bounds global/shared accesses and missing `__syncthreads()` barriers.
2. **Adversarial shape sweep**: Test aligned shapes (e.g., $M=N=K=1024$), non-multiple-of-tile shapes (e.g., $M=137, N=509, K=313$), non-contiguous/strided views, and extreme values (subnormals, large magnitudes).
3. **Cache-flushed timing**: Flush the L2 cache (allocating and writing a buffer $\ge 2 \times \text{L2\_size}$, e.g., $128\text{ MB}$ on H100) before each timed iteration, synchronize the target CUDA stream, and measure median latency with `cudaEventElapsedTime`.

### 4. Hardware Telemetry Extraction

Passing candidates are profiled with Nsight Compute (`ncu`) on representative shapes. Collecting every metric slows down the loop by $100\times$; production harnesses request a compact diagnostic set in a single replay pass:

| Nsight Compute Metric | Hardware Signal | Actionable Interpretation |
| :--- | :--- | :--- |
| `sm__throughput.avg.pct_of_peak_sustained_elapsed` | Compute pipe utilization | $< 50\%$ with high DRAM throughput $\implies$ memory-bound |
| `dram__throughput.avg.pct_of_peak_sustained_elapsed` | HBM bandwidth utilization | $> 75\%$ $\implies$ near memory roofline; fuse ops or quantize |
| `l1tex__t_sector_hit_rate.pct` | L1/TEX cache hit rate | Low hit rate + high sectors/req $\implies$ uncoalesced access |
| `l1tex__data_bank_conflicts_pipe_lsu_mem_shared_op_ld.sum` | Shared-memory load bank conflicts | $> 0$ $\implies$ add padding or XOR swizzle |
| `smsp__warp_issue_stalled_long_scoreboard_per_warp_active.pct` | Warps stalled waiting on global/TEX | High $\implies$ increase `cp.async`/TMA stages or occupancy |
| `smsp__warp_issue_stalled_barrier_per_warp_active.pct` | Warps stalled at `__syncthreads()` | High $\implies$ imbalanced warps or excessive sync points |

### 5. Candidate Archive and Feedback Synthesis

Raw CSV rows from `ncu` are verbose and noisy. A **Feedback Synthesizer** translates metrics into a concise, deterministic diagnosis attached to the candidate's archive entry:

- Compute arithmetic intensity $I = \frac{\text{FLOPs}}{\text{Bytes}_{\text{HBM}}}$ and compare against the hardware ridge point $I^* = \frac{\Pi_{\text{peak}}}{\beta_{\text{HBM}}}$.
- Rank the top two warp-stall reasons and tie them to exact line numbers via `-lineinfo` SASS correlation when available.
- Maintain a **MAP-Elites** or **UCB1** archive keyed by `(regime, strategy)` so the agent retains diverse parents (e.g., a low-register high-occupancy kernel alongside a high-register persistent kernel) rather than collapsing prematurely onto one local optimum.

## Concrete Loop Harness Implementation

The following Python harness demonstrates the core evaluation, `ptxas` spill check, L2 cache flush, and `ncu` CSV extraction used inside an autonomous kernel loop:

```python
import csv
import io
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
import torch


@dataclass
class ProfileResult:
    passed: bool
    latency_ms: float
    tflops: float
    sm_pct: float
    dram_pct: float
    long_scoreboard_pct: float
    bank_conflicts: float
    diag_summary: str


def flush_l2_cache(device: torch.device, size_mb: int = 128) -> None:
    """Overwrite a buffer >= 2x L2 capacity to evict resident lines."""
    num_elements = (size_mb * 1024 * 1024) // 4
    buf = torch.empty(num_elements, dtype=torch.int32, device=device)
    buf.zero_()
    torch.cuda.synchronize(device)


def bench_kernel_ms(fn, args, warmup: int = 10, iters: int = 30) -> float:
    """Measure median GPU execution time with L2 flushing between runs."""
    device = args[0].device
    for _ in range(warmup):
        fn(*args)
    torch.cuda.synchronize(device)

    timings = []
    for _ in range(iters):
        flush_l2_cache(device)
        start = torch.cuda.Event(enable_timing=True)
        end = torch.cuda.Event(enable_timing=True)
        start.record()
        fn(*args)
        end.record()
        torch.cuda.synchronize(device)
        timings.append(start.elapsed_time(end))

    timings.sort()
    return timings[len(timings) // 2]


def run_ncu_metrics(script_path: Path) -> dict[str, float]:
    """Run Nsight Compute on a standalone kernel harness and parse key metrics."""
    metrics = ",".join([
        "sm__throughput.avg.pct_of_peak_sustained_elapsed",
        "dram__throughput.avg.pct_of_peak_sustained_elapsed",
        "smsp__warp_issue_stalled_long_scoreboard_per_warp_active.pct",
        "l1tex__data_bank_conflicts_pipe_lsu_mem_shared_op_ld.sum",
    ])
    cmd = [
        "ncu",
        "--metrics", metrics,
        "--csv",
        "--target-processes", "all",
        "python3", str(script_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return {}

    parsed: dict[str, float] = {}
    reader = csv.DictReader(
        line for line in proc.stdout.splitlines() if not line.startswith("==")
    )
    for row in reader:
        name = row.get("Metric Name", "")
        val = row.get("Metric Value", "0").replace(",", "")
        try:
            parsed[name] = float(val)
        except ValueError:
            continue
    return parsed


def synthesize_feedback(m: dict[str, float], tflops: float) -> str:
    """Convert raw Nsight Compute counters into actionable agent guidance."""
    sm = m.get("sm__throughput.avg.pct_of_peak_sustained_elapsed", 0.0)
    dram = m.get("dram__throughput.avg.pct_of_peak_sustained_elapsed", 0.0)
    sb = m.get("smsp__warp_issue_stalled_long_scoreboard_per_warp_active.pct", 0.0)
    bc = m.get("l1tex__data_bank_conflicts_pipe_lsu_mem_shared_op_ld.sum", 0.0)

    notes = [f"Achieved {tflops:.1f} TFLOPS (SM={sm:.1f}%, DRAM={dram:.1f}%)."]
    if dram > 70.0 and sm < 40.0:
        notes.append("Regime: Memory-bandwidth bound. Increase tile reuse or fuse epilogue.")
    if sb > 25.0:
        notes.append(f"Bottleneck: {sb:.1f}% long-scoreboard stalls. Add cp.async/TMA prefetch stages.")
    if bc > 1000:
        notes.append(f"Bottleneck: {int(bc)} SMEM load bank conflicts. Apply XOR swizzle or padding.")
    return " ".join(notes)
```

## Worked Optimization Trace on H100

Consider an autonomous loop synthesizing an FP16 GEMM ($M = N = K = 4096$, total work $2 \cdot 4096^3 \approx 1.374 \times 10^{11}\text{ FLOPs}$) on an NVIDIA H100 SXM5 ($\Pi_{\text{peak}} = 989\text{ TFLOPS}$, $\beta_{\text{HBM}} = 3.35\text{ TB/s}$):

1. **Iteration 1 (Naive Tiled CUDA)**: Agent generates a $64 \times 64 \times 32$ shared-memory tiled kernel without `wmma`/`mma.sync`.
   - `ncu` report: $T = 5.12\text{ ms}$ ($26.8\text{ TFLOPS}$), `sm__throughput = 88%` (ALU pipe saturated with FP16 FMA instead of Tensor Cores).
   - Feedback: *"Target Tensor Core instructions (`mma.sync` / `wgmma`) instead of scalar/vector FMA."*
2. **Iteration 2 (`mma.sync` + Synchronous SMEM Load)**: Agent switches to `mma.sync.m16n8k16` with $128 \times 128 \times 32$ tiles.
   - `ncu` report: $T = 0.443\text{ ms}$ ($310.2\text{ TFLOPS}$), `long_scoreboard = 41.3%`, `bank_conflicts = 482,000`.
   - Feedback: *"High long-scoreboard stalls and SMEM bank conflicts. Overlap global-to-SMEM loads with compute using 3-stage `cp.async` and swizzle shared-memory columns."*
3. **Iteration 3 (3-Stage `cp.async` + XOR Swizzle)**: Agent introduces `cp.async.cg.shared.global` with a 3-stage circular buffer and `col ^ (row & 7)` swizzling.
   - `ncu` report: $T = 0.191\text{ ms}$ ($719.4\text{ TFLOPS}$), `long_scoreboard = 9.4%`, `bank_conflicts = 0`.

Each transition is driven not by blind trial-and-error, but by **causal attribution** from hardware counters to specific microarchitectural transformations.

> [!TIP]
> Cap the context window fed to the agent to the last 2–3 ancestor candidates plus the compact `synthesize_feedback` string. Dumping full 200-column `ncu` CSVs degrades LLM reasoning and wastes tokens on irrelevant counters.
