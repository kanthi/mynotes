# Incremental kernel builds with Nix dynamic derivations

This chapter distills the December 2026 engineering write-up from Hugging Face's `kernels-community` ([Daniël de Kok and David Holtz, "Incremental kernel builds with Nix dynamic derivations"](https://huggingface.co/blog/kernels-community/incremental-kernel-builds-dynamic-derivations)): how `kernel-builder` uses Nix **dynamic derivations**, the Nix 2.36 daemon RPC interface, and [`nix-ninja`](https://github.com/pdtpartners/nix-ninja) to turn monolithic GPU kernel builds into fine-grained, cached compilation-unit derivations without Import From Derivation (IFD).

## Why whole-package caching falls short for kernels

Nix normally caches outputs at package granularity. When you build a library from `nixpkgs`, the binary cache returns a single store path representing the entire package:

```bash
$ nix build --print-out-paths nixpkgs#libssh2
/nix/store/1nlgh3gk1lyn59d1zcw71ksp0x2a15ih-libssh2-1.11.1
```

`kernel-builder` follows the same model by default—each Torch/CUDA/platform variant produces one output store path:

```bash
$ nix build --print-out-paths .#redistributable.torch215-cu134-x86_64-linux
/nix/store/6xi62idhbs2w7dzldyaza3wq9s9hfg9w-relu-torch-ext
```

That works for small packages, but GPU kernels (such as Flash Attention) can take hours to compile, and `kernel-builder` builds many Torch and CUDA variants per kernel. When the entire kernel lives inside a single derivation, editing one `.cu` file invalidates the whole derivation and triggers a full rebuild of every compilation unit across every variant.

The goal is to cache at the granularity of **individual compilation units** (an idea originally explored in Chapter 10 of [Eelco Dolstra's 2006 Nix PhD thesis](https://edolstra.github.io/pubs/phd-thesis.pdf)), plus a thin wrapping derivation that links the object files and runs checks.

## Translating Ninja build rules into Nix derivations

Rather than asking kernel authors to hand-write a Nix derivation for every source file, `kernel-builder` reuses the build graph that CMake already generates as a Ninja file. Ninja declares outputs, explicit inputs, implicit dependencies, and the command rules to produce each output.

For example, in a simplified CUDA build of a ReLU kernel, compiling `relu.cu.o` looks like:

```text
build relu.cu.o: nvcc_rule relu.cu
  DEP_FILE = relu.cu.o.d
```

And linking the final shared library depends on the compiled object files plus CUDA/Torch shared libraries:

```text
build _relu_cuda_b1298e0.abi3.so: cxx_linker torch_binding.cpp.o relu.cu.o | [CUDA/Torch shared libraries]
```

This already forms a DAG: building `_relu_cuda_b1298e0.abi3.so` requires `relu.cu.o` and `torch_binding.cpp.o` first, while `DEP_FILE` captures implicit header dependencies in Makefile format. Converting each Ninja rule into a Nix derivation lets Nix reuse every unchanged object file straight from `/nix/store`. Most of this translation is already handled by [`nix-ninja`](https://github.com/pdtpartners/nix-ninja).

> [!NOTE]
> Generated source files complicate static analysis because their includes cannot be scanned until after generation. Those edge cases are solvable within the same Ninja-to-Nix model and do not change the overall architecture.

## Why IFD fails here—and how dynamic derivations solve it

Nix builds execute in two sequential phases:

1. **Evaluation phase**: Nix interprets `.nix` expressions and writes normalized store derivations (`.drv` files such as `/nix/store/jqi81ycdz6ap38r1bmfccypcvyy78vgb-relu-torch-ext.drv`).
2. **Build phase**: Nix realizes those `.drv` files to produce output paths (such as `/nix/store/6xi62idhbs2w7dzldyaza3wq9s9hfg9w-relu-torch-ext`).

That split creates a phase mismatch: CMake and Ninja (and therefore `nix-ninja`) run in the **build phase**, whereas Nix traditionally needs all `.drv` definitions in the **evaluation phase**.

### The Import From Derivation (IFD) bottleneck

The traditional workaround is **Import From Derivation (IFD)**, where evaluation imports the output of a build:

```nix
let
  pkgs = import <nixpkgs> {};
  # A derivation that writes Nix to its output path.
  generatedNix = pkgs.runCommand "hello-expr.nix" {} ''
    echo 'pkgs: pkgs.hello' > $out
  '';
in
  # Import the output of the derivation during evaluation.
  (import generatedNix) pkgs
```

Each IFD call **blocks the evaluator** until the imported derivation finishes building. For kernel builds, that forces evaluation to wait while heavy dependencies—such as Torch, ROCm, CUDA, and the C library—are fetched or built. Worse, every kernel build variant triggers its own separate IFD barrier, serializing what should be parallel work.

For broader strategies to eliminate IFD in CI, see [NixCon 2025: Deep Dives](09-nixcon-2025-deep-dives.md) and [NixCon 2026: Core, Builds, and Stores](10-nixcon-2026-core-builds-and-stores.md).

### Dynamic derivations and the Nix 2.36 daemon RPC

![IFD vs dynamic derivations for incremental kernel builds](../../images/diagram-nixos-dynamic-derivations-incremental.svg)

Experimental **dynamic derivations** let one derivation depend on a `.drv` file produced during the build of another derivation. Instead of bouncing back into evaluation, `kernel-builder` converts the Ninja file into a Nix build graph during the build phase and then realizes that graph as an input to the downstream linking derivation.

Historically, dynamic derivations were awkward for multi-node graphs because a derivation's output had to be a single `.drv` file. Starting with **Nix 2.36**, Nix exposes a **daemon RPC interface** allowing a build to ask `nix-daemon` over the socket to place multiple generated `.drv` files directly into the store. That lets a single build stage emit the entire compilation-unit graph and hand it off to Nix for parallel scheduling.

On the **first (cold) build**, dynamic derivations do not compile faster than a regular build given the same core count: both compile the same files with the same parallelism. The difference is that every object file lands in `/nix/store` as its own derivation output. On subsequent rebuilds after a small source edit, Nix compiles only the affected derivation(s), relinks the kernel, and fetches all unchanged object files directly from the store.

## Enabling incremental builds in `kernel-builder`

Incremental builds require **Nix 2.36 or later** with the `dynamic-derivations` experimental feature enabled.

In `nix.conf`:

```ini
experimental-features = flakes nix-command dynamic-derivations
```

On NixOS:

```nix
nix = {
  package = pkgs.nixVersions.nix_2_36;
  extraOptions = ''
    experimental-features = dynamic-derivations nix-command flakes
  '';
};
```

Because the feature is experimental in `kernel-builder`, standard outputs (`bundle`, `redistributable.*`) continue to use regular monolithic builds. An `incremental` attribute mirrors those outputs with incremental compilation enabled:

```bash
$ nix build -L .#incremental.redistributable.torch215-cu134-x86_64-linux
```

## Benchmarks

The `kernels-community` team benchmarked two kernels from [`huggingface/kernels-community`](https://github.com/huggingface/kernels-community)—`causal-conv1d` and `layer-norm`—by editing a single `.cu` file (`ln_fwd_1024.cu` for `layer-norm`) and rebuilding both normally and incrementally:

| Kernel | Compilation units | Regular build | Incremental build | Time saved | Speedup |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `causal-conv1d` | 5 | 7.4 min | 53 s | 6.5 min | 8.5× |
| `layer-norm` | 58 | 39.6 min | 118 s | 37.7 min | 20× |

In `layer-norm`, the incremental rebuild recompiles the single modified unit, relinks the kernel, and reuses the other 57 object files from `/nix/store`. Across all **20 `x86_64-linux` Torch/CUDA build variants** of `layer-norm`, the estimated CI compute for a one-file edit drops from roughly **13 hours** to around **40 minutes**—saving more than 12 hours per change.

### Cold-build numbers and fixed overhead

First (cold) builds also stayed competitive in the benchmark:

- `causal-conv1d` cold build: **6.8 min** (regular) vs. **6.3 min** (incremental)
- `layer-norm` cold build: **30.8 min** (regular) vs. **26.5 min** (incremental)

### Benchmark environment

- Hardware: 16 vCPU, 56 GiB RAM VM (Intel Core i9-14900KF), 10 cores allocated to both builds
- Software: Nix `2.36.0`, `kernel-builder` commit [`0ff339e`](https://github.com/huggingface/kernels/commit/0ff339e9ce37e9a02003ae7c2543e74c691fb80e)
- Methodology: Median of 3 runs (2 runs for the regular `layer-norm` build), excluding dependency downloads

## Limitations and trade-offs

Incremental builds are not a silver bullet for every change:

- **Cold builds still compile everything**: Nothing can be reused until object files exist in `/nix/store` (or a shared binary cache).
- **Widely included headers invalidate the graph**: Editing a header included by every compilation unit still forces all units to recompile.
- **Updating `kernel-builder` (`flake.lock`)**: Toolchain or flake input bumps typically trigger a full rebuild.
- **Fixed per-build overhead**: Evaluating the Nix code, translating the Ninja build graph, linking, and running kernel checks added roughly **20 s** to `causal-conv1d` rebuilds and **50 s** to `layer-norm` rebuilds.

> [!TIP]
> The speedup scales with the number of compilation units. For small kernels with only a few files, fixed overhead is noticeable; for large kernels like `layer-norm` (58 units) or Flash Attention, isolating single-file edits saves tens of minutes to hours per variant.

## Related chapters and resources

- [Nix 2.36 and the official installer](13-nix-2-36-release-and-installer.md) — Nix 2.36 toolchain overview and installation
- [NixCon 2026: Core, Builds, and Stores](10-nixcon-2026-core-builds-and-stores.md) — dynamic derivations and content-addressed derivation fundamentals
- [Content-Addressed Derivations](../08-internals/05-ca-derivations.md) — store hash mechanics behind build-time outputs
- [NixCon 2025: Deep Dives](09-nixcon-2025-deep-dives.md) — why IFD stalls parallel evaluation in CI
- [Original Hugging Face blog post](https://huggingface.co/blog/kernels-community/incremental-kernel-builds-dynamic-derivations) — source article with diagrams and benchmark figures
- [`pdtpartners/nix-ninja`](https://github.com/pdtpartners/nix-ninja) — Ninja-to-Nix translation tool
- [`huggingface/kernels` issues](https://github.com/huggingface/kernels/issues) — upstream feedback and bug reports for experimental `incremental` outputs
