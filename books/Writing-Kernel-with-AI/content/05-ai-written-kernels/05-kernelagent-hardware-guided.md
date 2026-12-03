---
title: Hardware-Guided Kernel Agents
---

# Hardware-Guided Kernel Agents

Blind evolutionary mutation treats a GPU as a black box: an agent proposes code changes, observes wall-clock latency, and guesses what to try next. **Hardware-Guided Kernel Agents** replace guesswork with microarchitectural causality. By grounding the agent in a structured Hardware Profile $H$, analytical roofline bounds, and mapped warp-stall telemetry, every code transformation directly targets the active physical bottleneck—whether global memory latency, shared-memory bank conflicts, register pressure, or Tensor Core underutilization.

## Representing the Target Hardware Profile

A hardware-guided agent begins with a machine-readable hardware specification $H$ injected into its planning prompt. For an NVIDIA H100 SXM5, the relevant constraints are:

```json
{
  "arch": "sm_90",
  "num_sms": 132,
  "warp_size": 32,
  "max_warps_per_sm": 64,
  "registers_per_sm_32bit": 65536,
  "max_registers_per_thread": 255,
  "shared_mem_per_sm_bytes": 233472,
  "l2_cache_bytes": 52428800,
  "hbm_bandwidth_tb_s": 3.35,
  "fp16_tc_tflops": 989.0,
  "ridge_point_flops_per_byte": 295.2
}
```

From $H$ alone, the agent computes feasibility constraints **before** generating code. For example, if a candidate tile $(B_M, B_N, B_K) = (128, 256, 64)$ uses $S = 4$ pipeline stages in FP16 ($2\text{ bytes}$):

$$
\text{SMEM}_{\text{stage}} = (B_M B_K + B_N B_K) \times 2 = (128 \cdot 64 + 256 \cdot 64) \times 2 = 49{,}152\text{ bytes}
$$

With $S = 4$ stages, $\text{SMEM}_{\text{total}} = 196{,}608\text{ bytes} < 233{,}472\text{ bytes}$—fitting exactly **1 CTA per SM**, which is optimal for persistent Hopper kernels, whereas $S = 5$ ($245{,}760\text{ bytes}$) fails compilation immediately.

## Analytical Bottleneck Classification

A hardware-guided agent classifies every profiled kernel into one of three physical regimes using Nsight Compute counters:

### 1. Roofline Regime Classification

Given measured kernel time $T$, total FLOPs $W$, and measured HBM bytes transferred $Q_{\text{HBM}}$ (from `dram__bytes.sum`), the achieved arithmetic intensity is $I = W / Q_{\text{HBM}}$. Comparing $I$ against the hardware ridge point $I^* = \Pi_{\text{peak}} / \beta_{\text{HBM}}$:

- **Memory-bandwidth bound ($I < I^*$ and $\text{DRAM\%} > 70\%$)**: Further ALU or Tensor Core optimizations cannot speed up the kernel. The agent must reduce $Q_{\text{HBM}}$ via operator fusion, weight/KV quantization, or larger tile reuse ($B_M, B_N$) to raise $I$.
- **Compute bound ($I \ge I^*$ and $\text{SM\%} > 75\%$)**: The kernel is near Tensor Core saturation. Gains come from instruction-level efficiency (`wgmma` vs `mma.sync`, eliminating address-calc overhead in the inner loop).
- **Latency / Stall bound ($\text{SM\%} < 60\%$ and $\text{DRAM\%} < 60\%$)**: Neither compute nor HBM is saturated. Execution is stalled on dependencies, synchronization, or shared-memory contention.

### 2. Mapping Warp Stall Counters to Code Transformations

In the latency-bound regime, `ncu` warp stall distributions point directly to the required code edit:

| Dominant Warp Stall Counter | Physical Cause | Deterministic Agent Transformation |
| :--- | :--- | :--- |
| `stall_long_scoreboard` | Waiting on global/L2/TEX loads | Convert synchronous loads to `cp.async` or TMA; increase pipeline stages $S$ |
| `stall_short_scoreboard` | Waiting on shared memory (`ldmatrix`/`lds`) | Reduce SMEM bank conflicts via XOR swizzle; overlap `ldmatrix` with `mma` |
| `stall_wait` / `stall_barrier` | Threads blocked at `__syncthreads()` or `bar.sync` | Split producer/consumer warps (warp specialization); remove redundant barriers |
| `stall_mio_throttle` | Shared-memory or SFU pipe queue full | Vectorize loads (`float4` / `uint4`), reduce redundant SMEM broadcasts |
| `stall_not_selected` | Warps ready, but scheduler busy | Healthy if $\text{SM\%}$ is high; if low, check instruction cache or issue width |

## Multi-Agent KernelAgent Architecture

A single monolithic prompt struggles to simultaneously reason about roofline math, emit bug-free PTX/CuTe syntax, and parse profiler CSVs. Production **KernelAgent** pipelines separate these responsibilities into four specialized roles:

1. **Roofline Planner**: Takes $(H, \text{shape}, \text{op})$ and outputs a constrained tile and memory-hierarchy plan (e.g., `B_M=128, B_N=128, B_K=64, stages=3, swizzle=XOR_3bit, warps=8`).
2. **Code Synthesizer**: Translates the plan into Triton, CuTe/CUTLASS, or CUDA C++ with inline PTX, adhering strictly to the Planner's resource budget.
3. **Hardware Diagnostician**: Runs `ptxas -v` + `ncu`, computes $I$ vs. $I^*$, identifies the top stall counter, and emits a structured JSON diagnosis—never raw CSV dumps.
4. **Anti-Reward-Hacking Verifier**: Enforces correctness, sanitizer cleanliness, and cold-L2 benchmarking before updating the archive.

```python
from dataclasses import dataclass


@dataclass
class HardwareSpec:
    name: str
    num_sms: int
    smem_per_sm_bytes: int
    regs_per_sm: int
    hbm_bw_tbs: float
    peak_tflops: float

    @property
    def ridge_point(self) -> float:
        return (self.peak_tflops * 1e12) / (self.hbm_bw_tbs * 1e12)


def check_tile_feasibility(
    hw: HardwareSpec,
    bm: int,
    bn: int,
    bk: int,
    stages: int,
    elem_bytes: int = 2,
    warps_per_cta: int = 8,
    regs_per_thread: int = 128,
) -> tuple[bool, str]:
    """Validate SMEM and register capacity before compiling a candidate."""
    smem_bytes = stages * (bm * bk + bn * bk) * elem_bytes
    if smem_bytes > hw.smem_per_sm_bytes:
        return False, f"SMEM overflow: {smem_bytes}B > {hw.smem_per_sm_bytes}B"

    regs_per_cta = warps_per_cta * 32 * regs_per_thread
    if regs_per_cta > hw.regs_per_sm:
        return False, f"Register overflow: {regs_per_cta} > {hw.regs_per_sm}"

    max_ctas_smem = hw.smem_per_sm_bytes // max(smem_bytes, 1)
    max_ctas_regs = hw.regs_per_sm // max(regs_per_cta, 1)
    ctas_per_sm = min(max_ctas_smem, max_ctas_regs)
    occupancy_warps = ctas_per_sm * warps_per_cta
    return True, f"Feasible: {ctas_per_sm} CTA/SM ({occupancy_warps} warps/SM, {smem_bytes}B SMEM)"
```

## Worked Example: Counter-Driven Fused RMSNorm + Linear

Consider optimizing a fused RMSNorm + BF16 Linear projection ($M = 2048, K = 4096, N = 4096$) on H100 ($I^* = 295.2\text{ FLOPs/byte}$):

- **Step 1 (Planner)**: Total FLOPs $\approx 2 \cdot 2048 \cdot 4096^2 = 6.87 \times 10^{10}$. Minimum HBM traffic $\approx 2(2048 \cdot 4096 + 4096^2 + 2048 \cdot 4096) = 67.1\text{ MB}$, giving $I \approx 1024\text{ FLOPs/byte} > I^*$. The Planner classifies the problem as **compute-bound** and selects $(B_M, B_N, B_K) = (128, 128, 64)$ with $S = 3$ stages.
- **Step 2 (Diagnostician on v1)**: First synthesized kernel achieves $418\text{ TFLOPS}$ ($42\%$ of peak). `ncu` reports `stall_wait = 31%` and `stall_long_scoreboard = 24%`. The Diagnostician identifies that computing RMSNorm's row-wise `rsqrt` inside the main $K$-loop forces an extra global read of $X$ and a full CTA barrier per $K$-tile.
- **Step 3 (Targeted Revision v2)**: Guided by the diagnosis, the Synthesizer splits the kernel into a lightweight pre-pass (or 2-pass online variance reduction in registers) followed by a warp-specialized 3-stage `cp.async` GEMM mainloop. `stall_wait` drops to $4.2\%$ and throughput rises to $842\text{ TFLOPS}$ ($85.1\%$ of peak).

> [!TIP]
> Always include the **feasibility check** (`check_tile_feasibility`) inside the Planner loop. Filtering out impossible $(B_M, B_N, B_K, S)$ configurations in Python takes microseconds and saves minutes of failed `nvcc`/`triton` compilations.
