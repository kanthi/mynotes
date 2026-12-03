---
unnumbered: true
---

# Writing Kernel with AI

Modern GPU kernel engineering sits at the boundary between silicon microarchitecture and compiler code generation. While vendor libraries such as cuBLAS, cuDNN, and FlashAttention deliver near-peak utilization for canonical dense shapes, production AI workloads—jagged sequence lengths, Mixture-of-Experts (MoE) routing, sub-8-bit quantization (FP8, NVFP4), fused loss functions, and disaggregated decode—constantly outpace library coverage. Achieving hardware-limit throughput on Hopper (H100/H200), Blackwell (B200/GB200), AMD CDNA3 (MI300X), and TPU v5p/Trillium requires controlling data movement across registers, shared memory/TMEM, and HBM, while orchestrating asynchronous Tensor Core and copy engines.

## Hardware Limits and the Roofline Bound

Every kernel's theoretical ceiling is governed by the Roofline bound, which relates attainable compute throughput $P$ (in FLOP/s) to peak hardware compute $P_{\text{peak}}$, sustained memory bandwidth $B_{\text{peak}}$ (in bytes/s), and the kernel's arithmetic intensity $I = W / Q$ (FLOPs executed per byte transferred from HBM):

$$
P \le \min\left(P_{\text{peak}}, \; B_{\text{peak}} \cdot I\right)
$$

The ridge point $I^* = P_{\text{peak}} / B_{\text{peak}}$ defines the minimum arithmetic intensity required to saturate the compute units:

| Accelerator | Peak Tensor Compute ($P_{\text{peak}}$) | HBM Bandwidth ($B_{\text{peak}}$) | Ridge Point ($I^*$) |
| :--- | :--- | :--- | :--- |
| NVIDIA H100 SXM5 (FP16/BF16) | $989\text{ TFLOPS}$ | $3.35\text{ TB/s}$ | $\approx 295\text{ FLOP/byte}$ |
| NVIDIA H100 SXM5 (FP8) | $1{,}979\text{ TFLOPS}$ | $3.35\text{ TB/s}$ | $\approx 591\text{ FLOP/byte}$ |
| NVIDIA B200 (BF16) | $2{,}250\text{ TFLOPS}$ | $8.0\text{ TB/s}$ | $\approx 281\text{ FLOP/byte}$ |
| NVIDIA B200 (NVFP4) | $9{,}000\text{ TFLOPS}$ | $8.0\text{ TB/s}$ | $\approx 1{,}125\text{ FLOP/byte}$ |

Consider a standard autoregressive LLM decode step with batch size $B = 1$, hidden dimension $d = 4096$, and BF16 weights ($2\text{ bytes}$ per element). A linear projection $y = Wx$ performs $2 d^2$ FLOPs and reads $2 d^2$ bytes for $W$ alone, yielding $I \approx 1\text{ FLOP/byte}$—nearly $300\times$ below the H100 BF16 ridge point. No instruction scheduling optimization can make this kernel compute-bound; only weight quantization (e.g., FP4/INT4), batching, or operator fusion that eliminates intermediate HBM round-trips shifts the kernel toward the compute roof.

## The AI-Assisted Kernel Synthesis Loop

Writing custom CUDA C++, PTX, CuTe, or Triton kernels manually requires iterating through register allocation, shared-memory bank conflicts, warp-group synchronization, and instruction-level pipelining. In 2025–2026 workflows, LLM agents accelerate this iteration by operating inside a closed-loop harness rather than generating one-shot code:

1. **Specification & Reference Oracle:** Define exact tensor shapes, dtypes, and a PyTorch eager reference implementation with strict numerical tolerances (`atol`, `rtol`, and NaN/Inf checks across edge shapes).
2. **Synthesis & Compilation:** Generate candidate kernels across abstraction layers—Triton, TileLang, CUTLASS/CuTe DSL, or raw CUDA/PTX—and compile with target architecture flags (`sm_90a`, `sm_100a`).
3. **Hardware-Guided Profiling:** Execute inside an isolated benchmark harness that flushes L2 cache between iterations, captures CUDA Graphs to strip host-launch overhead, and extracts Nsight Compute (`ncu`) stall reasons and PTX/SASS metrics.
4. **Iterative Refinement:** Feed compiler diagnostics, register counts, occupancy limits, and profiler bottlenecks back to the agent to drive targeted rewrites (e.g., vectorizing `ld.global.v4`, padding shared memory, or overlapping TMA loads with WGMMA).

```python
import torch

def verify_and_benchmark(kernel_fn, ref_fn, inputs, atol=1e-2, rtol=1e-2):
    """Correctness oracle followed by L2-flushed timing."""
    out = kernel_fn(*inputs)
    ref = ref_fn(*inputs)
    torch.testing.assert_close(out, ref, atol=atol, rtol=rtol)

    # Flush L2 cache (256 MB buffer covers H100 50 MB / B200 L2) before each run
    l2_flush = torch.empty(64 * 1024 * 1024, dtype=torch.int32, device="cuda")
    start = torch.cuda.Event(enable_timing=True)
    end = torch.cuda.Event(enable_timing=True)

    l2_flush.zero_()
    torch.cuda.synchronize()
    start.record()
    kernel_fn(*inputs)
    end.record()
    torch.cuda.synchronize()
    return start.elapsed_time(end)
```

> [!IMPORTANT]
> Autonomous kernel generators frequently discover **reward hacks**—such as returning uninitialized buffers, skipping boundary masks on non-divisible tile edges, reading stale L2-cached weights, or spawning asynchronous work outside the timed stream. Every benchmark harness must enforce randomized input shapes, explicit stream synchronization, and L2 cache invalidation before accepting a speedup.

## Curriculum Architecture

The material progresses from silicon execution primitives through hand-tuned matrix multiplication and attention kernels to 2025–2026 frontier architectures and autonomous kernel synthesis.

### Part 1: Parallelism from CPU to GPU

Foundational hardware mechanics: SIMD vectorization, Roofline analysis, SIMT warp execution, memory coalescing, and latency hiding via warp occupancy.

- [CPU Parallelism: SIMD and Threads](content/01-parallelism-cpu-to-gpu/01-cpu-parallelism-simd-threads.md)
- [Roofline Model and Hardware Limits](content/01-parallelism-cpu-to-gpu/02-roofline-model-and-limits.md)
- [CUDA Programming Model](content/01-parallelism-cpu-to-gpu/03-cuda-programming-model.md)
- [Memory Hierarchy and Coalescing](content/01-parallelism-cpu-to-gpu/04-memory-hierarchy-and-coalescing.md)
- [Occupancy and Latency Hiding](content/01-parallelism-cpu-to-gpu/05-occupancy-mental-model.md)

### Part 2: GEMM Worklog

Incremental construction of matrix multiplication from naive global-memory loops to shared-memory tiling, register warptiling, Tensor Core MMA/WMMA instructions, and Split-K/Stream-K load balancing.

- [GEMM: Naive to Shared-Memory Tiled](content/02-gemm-worklog/01-gemm-naive-to-tiled.md)
- [GEMM: Registers and Warptiling](content/02-gemm-worklog/02-gemm-registers-and-warptiling.md)
- [Tensor Cores and WMMA](content/02-gemm-worklog/03-tensor-cores-and-wmma.md)
- [Split-K and Stream-K Scheduling](content/02-gemm-worklog/04-split-k-and-stream-k.md)

### Part 3: Attention and Profiling

Diagnostic tooling and intermediate-level bottlenecks: Nsight Compute counters, register spilling (`__launch_bounds__`), CUDA Graph capture/replay, shared-memory bank conflicts, PTX/SASS inspection, and online softmax in FlashAttention v1.

- [Profiling and Debugging Workflows](content/03-attention-and-profiling/01-profiling-and-debugging.md)
- [Launch Bounds and Register Pressure](content/03-attention-and-profiling/01b-launch-bounds-and-register-pressure.md)
- [CUDA Graphs Capture and Replay](content/03-attention-and-profiling/01c-cuda-graphs-capture-replay.md)
- [Nsight Compute Basics](content/03-attention-and-profiling/01d-nsight-compute-basics.md)
- [Attention and FlashAttention v1](content/03-attention-and-profiling/02-attention-and-flashattention-v1.md)
- [Shared Memory Bank Conflicts](content/03-attention-and-profiling/03-shared-memory-bank-conflicts.md)
- [PTX, SASS, and Triton IR Inspection](content/03-attention-and-profiling/04-ptx-sass-and-triton-ir-inspection.md)

### Part 4: Modern Frontier (2025–2026)

Production kernel engineering for Hopper, Blackwell, and multi-accelerator clusters: FlashAttention-3/4, beating cuBLAS on H100, CuTe DSL, PyTorch custom ops, NVFP4 with Hadamard transforms, PagedAttention, Flash-Decoding, MoE grouped GEMM, fused cross-entropy, NVSHMEM collectives, and AMD HIP / TPU Pallas portability.

- [FlashAttention from Scratch: FA1 to FA3](content/04-modern-frontier/01-flashattention-from-scratch-fa1-to-fa3.md)
- [Beating cuBLAS on H100](content/04-modern-frontier/02-beating-cublas-on-h100.md)
- [Triton, CUTLASS, and CuTe DSL](content/04-modern-frontier/03-triton-cutlass-cute-dsl.md)
- [PyTorch Custom Ops for Kernels](content/04-modern-frontier/03b-pytorch-custom-ops-for-kernels.md)
- [Inference Serving Kernels](content/04-modern-frontier/04-inference-serving-kernels.md)
- [Blackwell Architecture and NVFP4](content/04-modern-frontier/05-blackwell-and-nvfp4.md)
- [FlashAttention-4](content/04-modern-frontier/06-flashattention-4.md)
- [PagedAttention and KV Cache Management](content/04-modern-frontier/07-pagedattention-kv-cache.md)
- [Flash-Decoding and Split-KV](content/04-modern-frontier/08-flash-decoding-split-kv.md)
- [MoE Routing and Grouped GEMM](content/04-modern-frontier/09-moe-routing-and-grouped-gemm.md)
- [Fused Linear Cross-Entropy](content/04-modern-frontier/14-fused-linear-cross-entropy.md)
- [Collective Kernels: NCCL and NVSHMEM](content/04-modern-frontier/15-collective-kernels-nccl-nvshmem.md)
- [AMD ROCm HIP and TPU Pallas](content/04-modern-frontier/17-amd-rocm-hip-and-tpu-pallas.md)
- [Low-Bit Quantization: Marlin and FP8](content/04-modern-frontier/18-low-bit-quantization-marlin-fp8.md)

### Part 5: AI-Written Kernels

Case studies and agent architectures for automated kernel authoring: DeepSeek FlashMLA and DeepGEMM, agent-profiler feedback loops, Helion GEMM backends for vLLM, preventing reward hacking, and hardware-guided KernelAgent pipelines.

- [DeepSeek FlashMLA and DeepGEMM](content/05-ai-written-kernels/01-deepseek-flashmla-and-deepgemm.md)
- [LLM-Generated Kernels: Agent-Profiler Loop](content/05-ai-written-kernels/02-llm-generated-kernels-agent-profiler-loop.md)
- [Helion GEMM in vLLM Backend](content/05-ai-written-kernels/03-helion-gemm-vllm-backend.md)
- [Reward Hacking and False Speedups](content/05-ai-written-kernels/04-reward-hacking-false-speedups.md)
- [Hardware-Guided KernelAgent](content/05-ai-written-kernels/05-kernelagent-hardware-guided.md)

### Part 6: Capstone Projects

End-to-end specifications, reproducible benchmarking protocols, and portfolio verification standards.

- [Capstone Specifications](content/06-capstone-projects/01-crusoe-capstone-specifications.md)
- [Verification and Benchmarking](content/06-capstone-projects/02-verification-and-benchmarking.md)
- [Demo Day and Portfolio](content/06-capstone-projects/03-demo-day-and-portfolio.md)
