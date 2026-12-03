---
title: Nsight Compute Basics for Kernel Authors
---

# Nsight Compute Basics for Kernel Authors

Two profilers anchor NVIDIA's performance toolchain, and they answer completely different questions:
- **Nsight Systems (`nsys`)** records a system-wide timeline—CPU threads, CUDA API calls, stream overlaps, NCCL collectives, and kernel durations. Use `nsys` to find *which* kernel dominates wall-clock time or where CPU launch gaps exist.
- **Nsight Compute (`ncu`)** pauses the application and replays a single kernel (or a narrow range of launches) across multiple passes to sample hardware performance counters inside the SM, L1/TEX, L2, and HBM controllers. Use `ncu` to understand *why* a kernel is slow.

Never use `ncu` to time an end-to-end training step or inference request: `ncu` serializes execution, flushes L2 caches between replay passes, and adds 10x–100x overhead. Use `nsys` to pick the target, then `ncu` to dissect it.

## Essential `ncu` CLI Workflows

Compile your CUDA C++ kernel with `-lineinfo` (and `-O3`) so Nsight Compute can map SASS instructions and hardware stall samples back to source lines without disabling compiler optimizations:

```bash
nvcc -arch=sm_90 -O3 -lineinfo my_kernel.cu -o my_kernel
```

For Triton kernels, line information is embedded automatically in the compiled cubin.

To profile a specific kernel without drowning in data from PyTorch's setup kernels, filter by kernel name regex and launch count:

```bash
# Profile only the 5th launch of kernels matching "flash_fwd" with full metrics
ncu --kernel-name "regex:flash_fwd" \
    --launch-skip 4 --launch-count 1 \
    --set full \
    -o flash_fwd_profile \
    python bench_flash.py
```

When iterating quickly in a terminal without opening the GUI, print targeted sections directly to stdout:

```bash
# Fast terminal summary: SpeedOfLight, Memory, and Warp Stall reasons
ncu --kernel-name "regex:my_gemm" \
    --launch-count 1 \
    --section SpeedOfLight \
    --section MemoryWorkloadAnalysis \
    --section WarpStateStats \
    ./my_kernel
```

> [!TIP]
> If your kernel executes inside a CUDA Graph, pass `--graph-profiling node` (default in recent `ncu` versions) or `--graph-profiling graph` depending on whether you want per-node counter breakdowns or whole-graph aggregates. Also ensure GPU clocks are locked (`sudo nvidia-smi -lgc <freq>`) when comparing two kernel versions so boost clock thermal throttling does not skew counter ratios.

## Reading Speed of Light (SOL) and the Roofline

The first table `ncu` prints is **GPU Speed Of Light Throughput**, which reports achieved utilization as a percentage of the GPU's theoretical peak for two primary subsystems:
- **Compute (SM) Throughput (%)**: Peak utilization of any SM execution pipeline (FP32, FP16, Tensor Core `HMMA`/`WGMMA`, INT32, SFU).
- **Memory Throughput (%)**: Peak utilization of any memory subsystem (HBM/DRAM, L2 cache, L1/TEX cache, or shared memory).

Interpreting the pair immediately classifies your kernel into one of three regimes:

| Compute (SM) % | Memory % | Regime | Primary Optimization Target |
| :--- | :--- | :--- | :--- |
| Low (< 40%) | High (> 75%) | **Memory-bandwidth bound** | Reduce HBM bytes (kernel fusion, FP8/BF16, vectorize `float4`), improve coalescing, increase L2 reuse. |
| High (> 75%) | Low (< 40%) | **Compute bound** | Increase Tensor Core utilization, reduce instruction count, eliminate bank conflicts / `mio_throttle`. |
| Low (< 40%) | Low (< 40%) | **Latency / tail-effect bound** | Increase occupancy, hide memory latency with `cp.async`/TMA, fix small grid (wave quantization), or reduce `__syncthreads()` barriers. |

### The Hardware Roofline Check

In the `--set full` report, Nsight Compute plots your kernel on the **Floating Point Operations Roofline** (and Tensor Core Roofline). The ridge point separating memory-bound from compute-bound execution is:

$$I_{\text{ridge}} = \frac{\text{Peak Compute (FLOP/s)}}{\text{Peak HBM Bandwidth (Bytes/s)}}$$

On an **H100 SXM** (989 TFLOPS FP16 Tensor Core, 3.35 TB/s HBM3):

$$I_{\text{ridge, H100 FP16}} = \frac{989 \times 10^{12}}{3.35 \times 10^{12}} \approx 295\text{ FLOP/Byte}$$

On a **B200** (2,250 TFLOPS BF16/FP16 dense Tensor Core, 8.0 TB/s HBM3e):

$$I_{\text{ridge, B200 FP16}} = \frac{2250 \times 10^{12}}{8.0 \times 10^{12}} \approx 281\text{ FLOP/Byte}$$

If your kernel's measured arithmetic intensity $I = \text{FLOPs} / \text{HBM Bytes}$ is below $I_{\text{ridge}}$, it is physically impossible to reach peak Tensor Core throughput—no amount of SASS scheduling will help until you tile or fuse to reduce HBM traffic.

## Decoding Warp Stall Reasons (`WarpStateStats`)

Each SM sub-partition has a warp scheduler that picks one eligible warp per cycle. When a resident warp is *not* eligible to issue an instruction, hardware performance counters record **why** it was stalled (`smsp__pcsamp_warps_issue_stalled_*`). Reading the top 2–3 stall reasons tells you exactly what hardware bottleneck is holding back your warps:

| Stall Counter | Cycles (Typical) | Meaning & Diagnosis |
| :--- | :--- | :--- |
| `stalled_long_scoreboard` | 30–600 | Waiting on a global/local memory load (`LDG`/`LDL`) or texture fetch. Fix by coalescing loads, using `cp.async`/TMA double buffering, or increasing occupancy. |
| `stalled_short_scoreboard` | 20–50 | Waiting on shared memory (`LDS`), special function units (`sinf`, `expf`), or Tensor Core `MMA` / `WGMMA` completion. Often indicates shared memory bank conflicts or unpipelined `LDS` -> math dependencies. |
| `stalled_wait` | 2–15 | Fixed-latency pipeline dependency between back-to-back arithmetic instructions (e.g., `FFMA` depending immediately on the previous `FFMA`). Fix by increasing ILP (processing 2–4 elements per thread). |
| `stalled_barrier` | Variable | Warp reached `__syncthreads()` or `bar.sync` and is waiting for sibling warps in the block. Indicates **warp divergence** or load imbalance across warps. |
| `stalled_mio_throttle` | Variable | The Memory Input/Output instruction queue (shared memory, `LDS`/`STS`, SFU) is full. Often caused by excessive shared memory bank conflicts or too many uncoalesced `LDS.128` requests. |
| `stalled_lg_throttle` | Variable | The Local/Global memory instruction queue is full. Too many scalar `LDG.32` instructions issued back-to-back; vectorize with `LDG.128` (`float4`). |
| `stalled_not_selected` | — | **Healthy!** The warp was ready to issue, but the scheduler picked another eligible warp instead. High `not_selected` means your SM has plenty of latency-hiding capacity. |

> [!IMPORTANT]
> Always look at **Issued Warp Percentage** alongside stall reasons. If a kernel achieves 80% of peak HBM bandwidth and its top stall is `long_scoreboard`, that is expected—the memory bus is saturated. Only treat a stall reason as a bug when **both** Compute % and Memory % are below target.

## Memory Workload Analysis: Sectors, Wavefronts, and Coalescing

The **Memory Workload Analysis** section breaks down traffic between the SM, L1/TEX, L2, and HBM. Two ratios expose most memory bugs immediately:

1. **Global Load/Store Sectors per Request**:
   - L1/L2 memory transactions operate on **32-byte sectors** (four 32-byte sectors form a 128-byte cache line).
   - When a 32-thread warp executes a coalesced `float` (`LDG.32`) load, it touches $32 \times 4 = 128$ bytes = **4 sectors per request** (100% coalescing efficiency).
   - For a coalesced `float4` (`LDG.128`) load, it touches $32 \times 16 = 512$ bytes = **16 sectors per request** (still 100% efficiency, zero wasted bytes).
   - If threads access strided memory (e.g., column-major access on a row-major matrix), each thread may hit a different 32-byte sector, resulting in **32 sectors per request**—meaning **87.5% of transferred cache-line bytes are thrown away**.
   - Check `ncu`'s **Memory Tables -> L1/TEX Global Load Access Pattern**: it explicitly flags *"Uncoalesced Global Accesses"* and gives you the exact source line.

2. **Shared Memory Wavefronts per Request**:
   - Shared memory has **32 banks**, each 4 bytes wide (see [Shared Memory Bank Conflicts](03-shared-memory-bank-conflicts.md)).
   - A conflict-free 32-bit `LDS` across a warp completes in **1 wavefront**.
   - An $N$-way bank conflict serializes the instruction into **$N$ wavefronts**, directly inflating `stalled_short_scoreboard` and `stalled_mio_throttle`.

## Source-Level SASS Correlation

When you run `ncu --set full` (or `--section SourceCounters`), `ncu` collects **PC Sampling** data—periodically recording the exact Program Counter (PC) and stall reason of active warps.

In the Source view (GUI or `--page source` in CLI):
- You can inspect **CUDA C++ / Triton source** side-by-side with **PTX** and **SASS** (`LDG.E.128`, `LDS.128`, `HMMA.16816`, `FMA`, `DEPBAR`).
- Look for lines with high **Warp Stall Sampling** counts:
  - A spike on `LDG.E` followed by `long_scoreboard` on the next consumer instruction pinpoints the exact uncached global load.
  - A spike on `STS` or `LDS` with high `Wavefronts` pinpoints the exact shared memory bank conflict.
  - `LDL` / `STL` instructions appearing anywhere in SASS indicate **register spilling** to local memory (see [__launch_bounds__ and Register Pressure](01b-launch-bounds-and-register-pressure.md)).

```bash
# Export source-level stall counters directly in the terminal
ncu --kernel-name "regex:my_kernel" \
    --launch-count 1 \
    --section SourceCounters \
    --page source \
    ./my_kernel
```

With `--page source`, you can verify in seconds whether an optimization actually eliminated a `LDL` spill, turned `LDG.E.32` into `LDG.E.128`, or reduced shared memory wavefronts from 32 down to 1.
