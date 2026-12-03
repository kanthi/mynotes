---
title: CUDA Graphs — Capture and Replay
---

# CUDA Graphs — Capture and Replay

Launching a CUDA kernel from the host is not free. Every eager `kernel<<<grid, block, 0, stream>>>(...)` call traverses the CUDA runtime, validates arguments, constructs a work descriptor in host pinned memory, updates the stream's command queue, and rings a PCIe/NVLink doorbell so the GPU's Copy/Compute Engine fetches the descriptor. On modern Linux systems, that host-side dispatch costs roughly **3 to 10 µs** per kernel—even if the kernel itself executes in **1.5 µs** on the GPU.

In large-batch training or prefill, kernels run for hundreds of microseconds, so a 5 µs launch gap is noise. In **LLM autoregressive decode** (batch size 1–16) or fine-grained micro-kernel pipelines (RMSNorm, RoPE, residual add, QKV projection, attention, SwiGLU), a single transformer layer can contain 15–30 tiny kernels, each taking 2–8 µs. Across 32–80 layers, eager launch overhead exceeds GPU compute time, leaving the SMs idle between kernels.

![Comparison of eager CUDA kernel launches with idle CPU gaps between kernels versus CUDA Graph replay launching an entire captured DAG in one host call.](../../images/diagram-cuda-graphs.svg)

## The Latency Math: Eager Dispatch vs. Graph Replay

Consider a pipeline of $K$ sequential kernels where each kernel takes $T_{\text{gpu},i}$ on the device and $T_{\text{cpu},i}$ to submit from the host. When $T_{\text{cpu},i} > T_{\text{gpu},i}$, the CPU cannot stay ahead of the GPU, and every kernel incurs an inter-kernel bubble:

$$T_{\text{eager}} \approx \sum_{i=1}^{K} \max(T_{\text{cpu},i},\, T_{\text{gpu},i}) + T_{\text{tail}}$$

With a **CUDA Graph**, the entire directed acyclic graph (DAG) of kernels, `memcpy`/`memset` nodes, and inter-stream event dependencies is recorded once, compiled into a pre-validated GPU command buffer, and launched with a single host call (`cudaGraphLaunch`):

$$T_{\text{graph}} \approx T_{\text{launch\_graph}} + \text{critical\_path}(\text{DAG})$$

For a 1,000-kernel transformer decode step where each kernel averages $T_{\text{gpu}} = 3\text{ }\mu\text{s}$ and $T_{\text{cpu}} = 6\text{ }\mu\text{s}$:
- **Eager execution**: $1000 \times 6\text{ }\mu\text{s} \approx 6.0\text{ ms}$ (50% GPU idle time).
- **CUDA Graph replay**: $1 \times 15\text{ }\mu\text{s} + 1000 \times 3\text{ }\mu\text{s} \approx 3.015\text{ ms}$—nearly a **2x speedup** with zero changes to any kernel's SASS.

## Building Graphs: Stream Capture vs. Explicit API

CUDA provides two ways to construct a `cudaGraph_t`:

### 1. Stream Capture (Most Common)

Stream capture intercepts all work submitted to a stream (and any child streams forked via `cudaEventRecord` / `cudaStreamWaitEvent`) without executing it on the GPU:

```cuda
#include <cuda_runtime.h>

__global__ void scale_add(const float* a, const float* b, float* c, float alpha, int n) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < n) c[i] = alpha * a[i] + b[i];
}

int main() {
    const int n = 1 << 16;
    float *d_a, *d_b, *d_c;
    cudaMalloc(&d_a, n * sizeof(float));
    cudaMalloc(&d_b, n * sizeof(float));
    cudaMalloc(&d_c, n * sizeof(float));

    cudaStream_t stream;
    cudaStreamCreate(&stream);

    // Warmup run (ensures cuBLAS/cuDNN handles and lazy allocations are initialized)
    scale_add<<<n / 256, 256, 0, stream>>>(d_a, d_b, d_c, 0.5f, n);
    cudaStreamSynchronize(stream);

    // 1. Capture
    cudaGraph_t graph;
    cudaStreamBeginCapture(stream, cudaStreamCaptureModeGlobal);
    for (int step = 0; step < 10; ++step) {
        scale_add<<<n / 256, 256, 0, stream>>>(d_a, d_b, d_c, 0.5f, n);
    }
    cudaStreamEndCapture(stream, &graph);

    // 2. Instantiate into an executable graph
    cudaGraphExec_t graph_exec;
    cudaGraphInstantiate(&graph_exec, graph, nullptr, nullptr, 0);

    // 3. Replay many times with a single host call
    for (int iter = 0; iter < 100; ++iter) {
        cudaGraphLaunch(graph_exec, stream);
    }
    cudaStreamSynchronize(stream);

    cudaGraphExecDestroy(graph_exec);
    cudaGraphDestroy(graph);
    cudaStreamDestroy(stream);
    cudaFree(d_a);
    cudaFree(d_b);
    cudaFree(d_c);
    return 0;
}
```

Stream capture supports three modes that control what other host threads are allowed to do while capture is active:
- `cudaStreamCaptureModeGlobal`: Disallows unsafe CUDA calls (such as `cudaMalloc` or synchronous `cudaMemcpy` on the legacy default stream) across all threads in the process.
- `cudaStreamCaptureModeThreadLocal`: Allows other threads to perform normal CUDA work concurrently, only restricting the capturing thread.
- `cudaStreamCaptureModeRelaxed`: Allows the capturing thread itself to call certain non-captured APIs (like `cudaDeviceGetAttribute`), useful when third-party libraries query device properties mid-capture.

### 2. Explicit Graph Construction API

When you need programmatic control over fan-out/fan-in dependencies without juggling multiple `cudaStream_t` and `cudaEvent_t` objects, build nodes directly with `cudaGraphCreate` and `cudaGraphAddKernelNode`:

```cuda
cudaGraph_t graph;
cudaGraphCreate(&graph, 0);

cudaKernelNodeParams params = {};
void* args[] = { &d_a, &d_b, &d_c, &alpha, &n };
params.func = (void*)scale_add;
params.gridDim = dim3(n / 256, 1, 1);
params.blockDim = dim3(256, 1, 1);
params.sharedMemBytes = 0;
params.kernelParams = args;

cudaGraphNode_t node_a, node_b;
cudaGraphAddKernelNode(&node_a, graph, nullptr, 0, &params);
cudaGraphAddKernelNode(&node_b, graph, &node_a, 1, &params); // node_b depends on node_a
```

## Instantiation, Memory Addresses, and Updates

`cudaGraphInstantiate` is the expensive step (hundreds of microseconds to milliseconds). During instantiation, the CUDA driver:
1. Topologically sorts the DAG and fuses adjacent launch descriptors.
2. Bakes every kernel's **grid/block dimensions, shared memory size, and raw device pointer arguments** into device-accessible command buffers.
3. Pre-allocates any stream-ordered `cudaMallocAsync` / `cudaFreeAsync` nodes into a static graph memory pool.

Because pointers and shapes are baked in at instantiation time, **every replay reads and writes the exact same virtual addresses**. If you need to feed new inputs on the next iteration, you have two choices:
1. **Copy new data into the static input buffers** (`cudaMemcpyAsync` into `d_a` before `cudaGraphLaunch`).
2. **Update the executable graph in-place** using `cudaGraphExecKernelNodeSetParams` (for a single node) or `cudaGraphExecUpdate` (comparing a newly captured `cudaGraph_t` against an existing `cudaGraphExec_t`). If the graph topology is identical and only kernel arguments (pointers, scalar parameters, grid dimensions) changed, `cudaGraphExecUpdate` patches the command buffer in microseconds without re-instantiating.

> [!TIP]
> On Hopper (SM90) and Blackwell (SM100), **Device-Side Graph Launch** (`cudaGraphInstantiateFlagDeviceLaunch`) lets a GPU kernel launch another `cudaGraphExec_t` directly via `cudaGraphLaunch(..., cudaStreamGraphTailLaunch)` or `cudaStreamGraphFireAndForget`. This eliminates CPU round-trips for data-dependent control flow such as speculative decoding verification loops.

## CUDA Graphs in PyTorch (`torch.cuda.CUDAGraph`)

In PyTorch, eager Python dispatch adds even more overhead (~15–50 µs per op) on top of the CUDA driver. `torch.cuda.CUDAGraph` captures both C++ ATen kernels and custom Triton/CUDA extensions into a single replayable graph:

```python
import torch

# Static buffers whose virtual addresses remain fixed across replays
static_x = torch.randn(8, 4096, device="cuda", dtype=torch.bfloat16)
static_w = torch.randn(4096, 4096, device="cuda", dtype=torch.bfloat16)
static_out = torch.empty(8, 4096, device="cuda", dtype=torch.bfloat16)

# 1. Warmup on a side stream (initializes cuBLAS workspace & allocator blocks)
s = torch.cuda.Stream()
s.wait_stream(torch.cuda.current_stream())
with torch.cuda.stream(s):
    for _ in range(3):
        torch.matmul(static_x, static_w, out=static_out)
torch.cuda.current_stream().wait_stream(s)

# 2. Capture into a private memory pool
g = torch.cuda.CUDAGraph()
with torch.cuda.graph(g):
    torch.matmul(static_x, static_w, out=static_out)

# 3. Replay with new input values copied into static_x
new_input = torch.randn(8, 4096, device="cuda", dtype=torch.bfloat16)
static_x.copy_(new_input)
g.replay()
```

`torch.compile(..., mode="reduce-overhead")` automates this pattern using CUDA Graph Trees, maintaining a shared memory pool across multiple graphs so intermediate activations do not leak or collide.

### Handling Dynamic Shapes in Serving Engines

Because CUDA Graphs bake tensor shapes and grid dimensions into the instantiated command buffer, variable batch sizes or sequence lengths cannot use a single graph directly. Production inference engines (vLLM, SGLang, TensorRT-LLM) solve this with **batch-size bucketing**:
- During server startup, capture graphs for a discrete ladder of padded batch sizes—for example, $B \in \{1, 2, 4, 8, 16, 24, 32, 48, 64, \dots, 512\}$.
- At runtime, pad an incoming batch of size $b$ up to the smallest captured bucket $B \ge b$, copy inputs into that bucket's static tensor, and call `g.replay()`.
- For kernels that depend on per-request metadata (like PagedAttention block tables and sequence lengths), store the metadata in pre-allocated GPU tensors and update those tensors via `copy_()` before replay—keeping the kernel's pointer arguments constant.

## Common Capture Failures and Pitfalls

1. **Host-device synchronization during capture**: Calling `cudaDeviceSynchronize()`, `cudaStreamSynchronize()`, `tensor.item()`, or `print(tensor)` inside a capture block fails immediately with `cudaErrorStreamCaptureUnsupported`, because the GPU cannot produce values while recording future work.
2. **CPU-side dynamic control flow**: An `if tensor.sum() > 0:` branch freezes whichever path was taken during capture. Use masked GPU operations (`torch.where`) or device-side conditional graph nodes (`cudaGraphAddNode` with `cudaGraphNodeTypeConditional` on CUDA 12.4+) instead.
3. **Synchronous `cudaMalloc` / `cudaFree`**: Standard `cudaMalloc` synchronizes the device and is forbidden during capture. In raw CUDA, use pre-allocated buffers or stream-ordered `cudaMallocAsync`; in PyTorch, `torch.cuda.graph(g)` automatically routes allocations through a graph-private caching allocator pool.
4. **Stale RNG states**: If a captured kernel reads a host-passed seed/offset pair, every replay generates identical random numbers unless the RNG offset lives in a GPU buffer incremented by a node inside the graph (which PyTorch's `CUDAGraph` handles automatically for its Philox generators).
