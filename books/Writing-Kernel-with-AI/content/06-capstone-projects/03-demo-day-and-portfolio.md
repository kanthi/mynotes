---
title: Demo Day Presentation & Portfolio
---

# Demo Day Presentation & Portfolio

Technical kernel reviews evaluate falsifiable systems claims rather than feature demos. A credible Demo Day defense and public portfolio repository connect every reported speedup directly to Roofline physics, `compute-sanitizer` verification, and reproducible `ncu` hardware counters.

## Five-minute engineering defense structure

Structure the presentation into five tightly budgeted segments so every claim is backed by an artifact in the repository:

| Segment | Time | Primary Artifact | Core Question Answered |
| :--- | :--- | :--- | :--- |
| **1. Bottleneck & Baseline** | 45 s | Arithmetic intensity calculation + baseline `ncu` trace | Why does cuBLAS, SDPA, or eager PyTorch underutilize the GPU in this regime? |
| **2. Kernel Architecture** | 90 s | Tile/SMEM/register diagram or PTX/SASS pipeline summary | How do your memory layout, scheduling, and fusion eliminate that bottleneck? |
| **3. Verification & Guardrails** | 45 s | `compute-sanitizer` log + `test_compile.py` output | What proves numerical parity, zero memory hazards, and `torch.compile` safety? |
| **4. Roofline & Ablation** | 60 s | Optimization trajectory table + Roofline plot | Which exact optimization moved which `ncu` counter, and what % of ceiling is reached? |
| **5. Crossover & Failure Modes** | 60 s | Shape-sweep speedup curve showing win/loss boundaries | Where does the kernel lose to the baseline, and how does dispatch handle it? |

> [!TIP]
> Spend zero slides explaining how CUDA warps or Tensor Cores work in general. Assume the review panel knows the hardware and focus immediately on the exact memory traffic, register footprint, or wave-quantization pathology of your target workload.

## Translating raw counters into an ablation story

An optimization claim is only persuasive when each architectural change is isolated in an ablation table linking code modifications to `ncu` hardware metrics. Below is a reference ablation format for a **Track 2** W4A16 decode GEMM ($M = 8, N = 4096, K = 14336$ on H100 SXM5, $\beta_{\text{HBM3}} = 3.35\text{ TB/s}$, $\text{Bytes}_{\text{HBM}} \approx 29.66\text{ MB}$):

| Optimization Stage | Median Latency ($\mu\text{s}$) | Effective Bandwidth ($\text{GB/s}$) | % of HBM Ceiling | Top `ncu` Limiter |
| :--- | :--- | :--- | :--- | :--- |
| **Baseline: BF16 cuBLAS** | 38.4 | 1,546 (BF16 weights) | 46.1% | Unfused weight volume ($2\times$ bytes) |
| **v1: Naive W4A16 (scalar loads)** | 64.2 | 462 | 13.8% | `Stall Long Scoreboard` (48.2%) |
| **v2: `uint4` 128-bit coalesced loads** | 21.7 | 1,367 | 40.8% | Wave quantization (32 CTAs on 132 SMs) |
| **v3: Split-K ($K_s = 8$) + SMEM reduction** | 11.4 | 2,602 | 77.7% | `Stall MIO Throttle` (19.5% INT4 unpack) |
| **v4: Fast bitwise LUT register unpack** | **9.8** | **3,026** | **90.3%** | HBM3 bandwidth saturated |

Notice how the final speedup over BF16 cuBLAS is computed transparently:

$$\text{Speedup} = \frac{38.4\text{ }\mu\text{s}}{9.8\text{ }\mu\text{s}} = 3.92\times$$

Always report the **geometric mean** speedup across the full target shape sweep alongside the minimum and maximum speedups:

$$S_{\text{geomean}} = \left(\prod_{i=1}^{n} \frac{t_{\text{baseline}, i}}{t_{\text{kernel}, i}}\right)^{1/n}$$

Arithmetic means of speedups distort performance when a single small shape has an outlier ratio; geometric mean preserves symmetry under inversion.

### Documenting crossover regimes honestly

Every specialized kernel has a crossover boundary where a general-purpose library wins. For example:

- **Track 1 (Block-Sparse Attention)**: When block sparsity drops below $\sim 45\%$, CSR mask lookup and irregular tile scheduling overhead cause dense FlashAttention-3 to match or beat the sparse kernel.
- **Track 2 (W4A16 Quantized GEMM)**: As batch size grows past $M \ge 64$, arithmetic intensity approaches the H100 ridge point ($I^* \approx 295.2\text{ FLOP/byte}$) and register dequantization ALU overhead makes fused W4A16 slower than dequantizing into FP8/BF16 and calling cuBLAS.
- **Track 3 (Fused Speculative Verification)**: At vocabulary sizes $V < 8192$ with $B = 1$, kernel launch overhead dominates and eager PyTorch with CUDA Graphs can match custom fusion.

Documenting the exact crossover threshold and implementing a clean dispatch guard in the `torch.library` wrapper signals production engineering maturity.

## Production packaging and portfolio repository standards

An evaluator or hiring engineer cloning your repository should be able to build, verify, and reproduce your headline numbers in under three minutes using the layout defined in [Crusoe Capstone Specifications & Problem Tracks](01-crusoe-capstone-specifications.md).

### Reproducible build and verification entrypoint

Provide a `Makefile` or `pyproject.toml` at the repository root that pins build flags (`-O3`, `--use_fast_math` only where numerically justified, target `sm_90a` / `sm_100a`) and exposes two single-line commands:

```makefile
# Makefile
.PHONY: build verify bench profile

build:
	pip install --no-build-isolation -e .

verify:
	pytest -v tests/test_correctness.py tests/test_compile.py
	bash tests/run_sanitizer.sh

bench:
	python benchmarks/bench_roofline.py --sweep --l2-flush-mb 256 --csv benchmarks/results.csv

profile:
	bash benchmarks/ncu_profile.sh
```

### Portfolio `README.md` checklist

Structure the repository `README.md` as a self-contained engineering report:

1. **Hardware and Software Manifest**: Exact GPU SKU, driver version, CUDA toolkit, PyTorch/Triton/CUTLASS commit hashes, and whether GPU clocks were locked during benchmarking.
2. **Headline Result & Roofline Chart**: One table comparing target track metrics against the baseline, paired with a Roofline plot showing both naive and final kernel coordinates.
3. **Architecture Summary**: Concise description of threadblock/warp tiling, shared-memory swizzling, async copy pipeline depth, and epilogue fusion.
4. **Verification Evidence**: Copy-pasted summary of `compute-sanitizer` (0 errors across all 4 tools), FP64 max-abs-error bounds, and `torch.compile(fullgraph=True)` pass status.
5. **Reproducibility Commands**: Exact commands to run `make verify` and `make bench`, plus committed `benchmarks/ncu_reports/latest_raw.csv` so reviewers can inspect counters without an H100/B200 node.

> [!IMPORTANT]
> Never commit unpinned `pip install` instructions or hardcoded local paths (`/home/user/...`) in benchmark scripts. Use `pathlib.Path(__file__).resolve().parent` and record `torch.__version__`, `torch.version.cuda`, and `torch.cuda.get_device_name(0)` directly in the benchmark CSV header.

## Technical Q&A defense matrix

Prepare quantitative answers for the four question categories evaluators consistently probe during Demo Day:

| Question Category | Typical Evaluator Probe | Required Quantitative Evidence |
| :--- | :--- | :--- |
| **Numerical Stability** | "Does your online softmax or INT4 group-scale accumulation drift at $N = 32768$?" | Worst-case `max_abs_err` and `rel_err` vs. FP64 oracle from `test_correctness.py` across $N \in [1, 32768]$ |
| **Wave Quantization** | "Why did you choose $128 \times 64$ tiles instead of $128 \times 128$?" | CTA count vs. SM count ($132$ on H100) showing tail-wave utilization and register-per-thread occupancy from `ncu` |
| **Compiler & Graph Safety** | "What happens when sequence length changes dynamically under `torch.compile`?" | `torch.library.opcheck` pass + `SymInt` dynamic-shape test proving zero recompilation storms |
| **Benchmark Integrity** | "Is your $3\times$ speedup just L2 cache residency or missing `cudaStreamSynchronize`?" | Reference to the $256\text{ MiB}$ L2 flush buffer and `cuda.Event` timing in [Verification, Profiling, and Benchmarking Harness](02-verification-and-benchmarking.md) |

## Summary

- Structure Demo Day as a **5-minute falsifiable systems defense**: baseline bottleneck, kernel architecture, sanitizer/compiler guardrails, counter-attributed Roofline ablation, and honest crossover boundaries.
- Report **geometric mean** speedups across full shape sweeps with L2-flushed median/IQR latencies and exact hardware ceiling percentages.
- Ship a **one-command reproducible repository** (`make verify && make bench`) with committed `ncu` CSV summaries and an explicit hardware/software manifest.
