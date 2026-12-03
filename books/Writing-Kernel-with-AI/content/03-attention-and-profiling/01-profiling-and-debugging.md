---
title: Profiling & Debugging Like a Pro
---

# Profiling & Debugging Like a Pro

Fast GPU kernels are built on two non-negotiable habits: verifying memory safety and numerical correctness before optimizing, and attributing every microsecond of runtime to a concrete hardware bottleneck using profiler counters rather than guesswork.

## Correctness First: Deterministic GPU Debugging

CUDA kernels execute asynchronously. A segfault or out-of-bounds write in kernel $A$ often surfaces as `cudaErrorIllegalAddress` inside an unrelated `cudaMemcpy` or kernel $B$ several milliseconds later.

### Isolating Asynchronous Failures

Force synchronous execution during debugging so the host stack trace points directly to the failing kernel launch:

```bash
CUDA_LAUNCH_BLOCKING=1 TORCH_USE_CUDA_DSA=1 python test_kernel.py
```

- `CUDA_LAUNCH_BLOCKING=1` serializes every kernel launch and checks for errors immediately after completion.
- `TORCH_USE_CUDA_DSA=1` enables PyTorch Device-Side Assertions, printing the failing thread/block index and assertion message from device code.

### `compute-sanitizer`: Finding Silent Memory and Sync Bugs

Before benchmarking any new CUDA or Triton kernel, run NVIDIA's `compute-sanitizer` across all four diagnostic tools:

```bash
# 1. Out-of-bounds global/shared/local accesses and misaligned pointers
compute-sanitizer --tool memcheck python test_kernel.py

# 2. Shared-memory data races (missing __syncthreads() or warp barriers)
compute-sanitizer --tool racecheck python test_kernel.py

# 3. Reads from uninitialized global or shared memory
compute-sanitizer --tool initcheck python test_kernel.py

# 4. Divergent __syncthreads() or invalid barrier usage
compute-sanitizer --tool synccheck python test_kernel.py
```

> [!WARNING]
> A kernel that passes numerical tolerance checks on one input shape can still contain a latent `racecheck` or `memcheck` bug that corrupts memory silently on a different GPU or warp schedule. Never trust benchmark numbers from a kernel that has not passed `memcheck` and `racecheck`.

## The Two-Tool Profiling Stack: `nsys` vs. `ncu`

GPU profiling splits cleanly into two complementary scopes:

| Tool | Scope | Primary Questions Answered | Typical Overhead |
| :--- | :--- | :--- | :--- |
| **Nsight Systems (`nsys`)** | System-wide timeline (CPU + GPU + NCCL) | Are there CPU dispatch gaps? Is the GPU starved by Python overhead? Do streams/comms overlap? | Low ($\sim 1\%$–$5\%$) |
| **Nsight Compute (`ncu`)** | Single-kernel microarchitecture | What is the Roofline placement? Why are warps stalling? Are there bank conflicts or register spills? | High (replays kernel $10\times$–$50\times$) |

### Capturing a System Timeline with `nsys`

```bash
nsys profile \
  --trace=cuda,nvtx,osrt \
  --cuda-memory-usage=true \
  -o trace_gemm \
  python benchmark.py
```

Inspect the timeline for three common system-level bottlenecks:
1. **Launch-bound gaps**: Empty spaces between small kernels on the GPU stream while the CPU runs Python/PyTorch dispatcher code. Fix with kernel fusion or CUDA Graphs (see [CUDA Graphs: Capture & Replay](01c-cuda-graphs-capture-replay.md)).
2. **Implicit host-device syncs**: Unexpected `cudaStreamSynchronize` calls triggered by `.item()`, `.cpu()`, or dynamic shape checks inside a hot loop.
3. **Unoverlapped collectives**: NCCL all-reduce/all-gather kernels running serially after compute instead of on a concurrent stream.

### Capturing Kernel Counters with `ncu`

Never profile an entire training step with `ncu --set full`; kernel replay will take minutes. Target the exact kernel name and skip warmup iterations:

```bash
ncu --set full \
  --kernel-name regex:gemm_warptiled \
  --launch-skip 5 \
  --launch-count 1 \
  -o profile_gemm \
  python benchmark.py
```

## Reading Nsight Compute Output

Focus on three sections of the `ncu` report in order: **Speed of Light (SOL)**, **Warp State Statistics**, and **Memory Workload Analysis**.

### 1. Speed of Light (SOL) Triage

SOL reports achieved throughput as a percentage of hardware peak for Compute (`SM %`) and Memory (`Mem %`):

- **`SM % < 60%` and `Mem % < 60%` (Latency-Bound)**: Neither compute pipes nor HBM are saturated. Typical causes: too few thread blocks to fill all SMs, low occupancy due to high register/SMEM usage, or frequent `__syncthreads()` barriers stalling warps.
- **`Mem % > 75%` and `SM % < 50%` (Memory-Bandwidth-Bound)**: The kernel is saturated by HBM or L2 traffic. Check global load coalescing (`sectors/request`), vectorization (`LDG.E.32` vs `LDG.E.128`), and L2 hit rate, or fuse adjacent memory-bound elementwise ops.
- **`SM % > 80%` (Compute-Bound)**: Examine which pipe is saturated (`pipe_fma`, `pipe_tensor`, `pipe_alu`). High `pipe_alu` relative to `pipe_fma` indicates excessive integer index arithmetic inside the inner loop.

### 2. Warp Stall Reasons and Their Fixes

Every cycle an active warp cannot issue an instruction, `ncu` records its stall reason:

| Stall Reason | Hardware Cause | Concrete Remediation |
| :--- | :--- | :--- |
| `stall_long_scoreboard` | Waiting on global memory (`LDG` from L1/L2/HBM) | Increase active warps/SM, prefetch via `cp.async` / TMA double buffering, or improve L2 tiling. |
| `stall_short_scoreboard` | Waiting on SMEM (`LDS`), special math (`MUFU`), or local memory | Prefetch SMEM into registers (register double buffering); eliminate register spills (`STL`/`LDL`). |
| `stall_barrier` | Warps waiting at `__syncthreads()` | Balance work across warps, shrink block size, or decouple producer/consumer warps. |
| `stall_mio_throttle` | SMEM / LSU / Tensor Core instruction queue is full | Vectorize `LDS.32` $\to$ `LDS.128` (`float4`) and fix SMEM bank conflicts. |
| `stall_not_selected` | Warp is ready to issue, scheduler chose another eligible warp | **Healthy**: indicates sufficient warp occupancy to hide latency. |

For deeper walkthroughs of these metrics, see [Nsight Compute Basics](01d-nsight-compute-basics.md), [Launch Bounds & Register Pressure](01b-launch-bounds-and-register-pressure.md), and [Shared Memory Bank Conflicts](03-shared-memory-bank-conflicts.md).

## Benchmarking Discipline: Avoiding False Speedups

Microbenchmarks routinely lie when cache state, GPU clocks, or asynchronous launches are uncontrolled:

1. **Lock GPU clocks or use base clocks**: Boost clocks throttle under sustained power/thermal load, making the first kernel appear artificially faster than the last. In `ncu`, `--clock-control base` (default) locks clocks; in Python benchmarks, lock clocks with `sudo nvidia-smi -lgc <freq>` or interleave A/B runs.
2. **Flush the L2 cache between iterations**: An H100 has $50\text{ MB}$ of L2 cache (Blackwell B200 has $126\text{ MB}$). Repeating a small GEMM or attention kernel on the same tensors measures **L2 bandwidth** ($> 10\text{ TB/s}$), not **HBM bandwidth** ($3.35\text{ TB/s}$). Always allocate and overwrite a scratch buffer larger than L2 before each timed iteration.
3. **Time with CUDA Events, not host wall-clock**: Host `time.perf_counter()` without `torch.cuda.synchronize()` measures only Python launch latency ($\sim 5\text{ }\mu\text{s}$). Use `torch.cuda.Event(enable_timing=True)` (or `triton.testing.do_bench`), run $10$–$25$ warmup iterations, and report the median and interquartile range across $\ge 100$ timed iterations.

```python
import torch

def benchmark_kernel(fn, *args, warmup=25, rep=100, l2_flush_mb=128):
    flush_buf = torch.empty(l2_flush_mb * 1024 * 1024 // 4, dtype=torch.float32, device="cuda")
    for _ in range(warmup):
        fn(*args)
    torch.cuda.synchronize()

    starts = [torch.cuda.Event(enable_timing=True) for _ in range(rep)]
    ends = [torch.cuda.Event(enable_timing=True) for _ in range(rep)]
    for i in range(rep):
        flush_buf.zero_()
        starts[i].record()
        fn(*args)
        ends[i].record()
    torch.cuda.synchronize()

    times_ms = sorted(s.elapsed_time(e) for s, e in zip(starts, ends))
    return times_ms[rep // 2]  # median in ms
```

> [!TIP]
> When evaluating AI-generated kernels, always verify that the kernel actually computes the full output without skipping work, mutating inputs in-place, or relying on warm L2 caches—failure modes cataloged in [Reward Hacking & False Speedups](../05-ai-written-kernels/04-reward-hacking-false-speedups.md).
