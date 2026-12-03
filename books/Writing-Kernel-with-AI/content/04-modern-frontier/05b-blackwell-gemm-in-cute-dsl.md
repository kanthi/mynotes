---
title: 'A Blackwell GEMM by Hand in CuTe DSL: TMA, mbarriers, TMEM, and tcgen05'
---

# A Blackwell GEMM by Hand in CuTe DSL: TMA, mbarriers, TMEM, and tcgen05

CUTLASS 4's **CuTe DSL** (`cutlass.cute`) brings the algebraic layout and atom abstractions of C++ CuTe directly into Python, compiling `@cute.jit` and `@cute.kernel` functions through MLIR and NVVM straight to SM100 SASS without writing C++ template metaprograms. Building a Blackwell GEMM $C = A B^\top$ from scratch in CuTe DSL requires wiring four hardware primitives together: **TMA bulk tensor loads**, **`mbarrier` ring-buffer synchronization**, **single-thread `tcgen05.mma` issuance**, and **TMEM allocation/readback**.

## CuTe DSL Execution Model on SM100

A Blackwell warp-specialized GEMM splits each CTA (e.g., 128 or 256 threads) into three asynchronous roles coordinated exclusively through shared-memory `mbarrier` objects:

1. **TMA Producer Warp**: A single elected thread (`cute.arch.elect_one()`) issues `cp.async.bulk.tensor` (TMA) loads for tiles of $A$ and $B$ into a multi-stage SMEM ring buffer, arming each stage's `full_mbarrier` with the expected byte count (`expect_tx`).
2. **MMA Issuer Warp**: A single elected thread waits on `full_mbarrier[stage]` and issues `tcgen05.mma` (`cute.gemm`) targeting a pre-allocated TMEM accumulator tile, then signals `empty_mbarrier[stage]` via `tcgen05.commit` once the SMEM operands are consumed.
3. **Epilogue Warps**: Once all $K$-tiles finish and the final `mma_done_mbarrier` flips, 4 warps (128 threads) load the FP32 accumulator slice from TMEM into registers (`tcgen05.ld`), cast to BF16/FP16, and write $C$ to GMEM.

## Defining Tiled Layouts and TMA Copy Atoms

In CuTe, a tensor's memory mapping is a pair `(Shape, Stride)` evaluated by inner product. For a tile of shape $(b_M, b_K) = (128, 64)$ in BF16 ($2\text{ bytes/elem}$), SM100 Tensor Cores require a 128-byte swizzled SMEM layout (`Swizzle<3, 4, 3>`) so TMA writes and `tcgen05.mma` reads hit zero shared-memory bank conflicts.

Inside `@cute.jit` (host-side setup), CuTe DSL constructs the TMA tensor maps (`CUtensorMap`) and `TiledMMA` descriptors automatically from the GMEM tensor shapes and the SM100 MMA atom:

```python
import cutlass
import cutlass.cute as cute
from cutlass.cute.nvgpu import cpasync, tcgen05

@cute.jit
def setup_blackwell_gemm(
    a_gmem: cute.Tensor,   # [M, K] BF16, K-major
    b_gmem: cute.Tensor,   # [N, K] BF16, K-major
    c_gmem: cute.Tensor,   # [M, N] BF16, N-major
    cta_tile_mnk=(128, 128, 64),
    num_stages: int = 4,
):
    # 1. Construct SM100 tcgen05 MMA op (1-SM CTA group, FP32 accumulate)
    mma_op = tcgen05.MmaF16BF16Op(
        ab_dtype=cutlass.BFloat16,
        acc_dtype=cutlass.Float32,
        instruction_shape=(128, 128, 16),
        cta_group=tcgen05.CtaGroup.ONE,
        a_src=tcgen05.OperandSource.SMEM,
        a_major=tcgen05.OperandMajorMode.K,
        b_major=tcgen05.OperandMajorMode.K,
    )
    tiled_mma = cute.make_tiled_mma(mma_op)

    # 2. Derive conflict-free SMEM layouts matching tcgen05 operand requirements
    a_smem_layout = tcgen05.make_smem_layout_a(
        tiled_mma, cta_tile_mnk, a_gmem.element_type, num_stages
    )
    b_smem_layout = tcgen05.make_smem_layout_b(
        tiled_mma, cta_tile_mnk, b_gmem.element_type, num_stages
    )

    # 3. Create TMA bulk-tensor copy atoms (GMEM -> SMEM)
    tma_a_atom, tma_a_tensor = cpasync.make_tiled_tma_atom(
        cpasync.CopyBulkTensorTileG2SOp(tcgen05.CtaGroup.ONE),
        a_gmem,
        cute.select(a_smem_layout, mode=[0, 1, 2]),
        (cta_tile_mnk[0], cta_tile_mnk[2]),
    )
    tma_b_atom, tma_b_tensor = cpasync.make_tiled_tma_atom(
        cpasync.CopyBulkTensorTileG2SOp(tcgen05.CtaGroup.ONE),
        b_gmem,
        cute.select(b_smem_layout, mode=[0, 1, 2]),
        (cta_tile_mnk[1], cta_tile_mnk[2]),
    )
    return tiled_mma, a_smem_layout, b_smem_layout, tma_a_atom, tma_a_tensor, tma_b_atom, tma_b_tensor
```

See [Triton, CUTLASS, and CuTe DSL](03-triton-cutlass-cute-dsl.md) for how CuTe's layout algebra composes `make_tiled_mma` and `make_smem_layout_a` under the hood.

## Ring-Buffer Pipeline with `mbarrier` and Phase Bits

With `num_stages = 4` slots in SMEM, the TMA producer and MMA consumer run ahead of each other around a circular buffer of size $S = 4$. Each slot $s \in \{0, 1, 2, 3\}$ owns two 64-bit `mbarrier` objects in SMEM:
- `full_mbar[s]`: Tracks whether TMA has finished writing stage $s$. Initialized with `arrive_count = 1`.
- `empty_mbar[s]`: Tracks whether `tcgen05.mma` has finished reading stage $s$. Initialized with `arrive_count = 1`.

Every `mbarrier` maintains an internal **1-bit phase** (initially `0`). When a thread calls `mbarrier_wait(bar, phase)`, it blocks until the barrier flips from `phase` to `phase ^ 1`. Therefore, each producer and consumer tracks its own local `(stage_idx, phase_bit)` pair, flipping `phase_bit ^= 1` each time `stage_idx` wraps from $S - 1$ back to $0$:

```text
Iteration k:    0       1       2       3       4       5       ...
stage_idx:      0       1       2       3       0       1       ...
phase_bit:      0       0       0       0       1       1       ...
```

Note a subtle edge case on the **first pass** through the ring buffer ($k < S$): the SMEM slots start empty, so the producer must *not* block waiting on `empty_mbar` for $k < S$ (or equivalently, the consumer's initial `empty_mbar` phase is initialized to `1`, so `wait(phase=0)` succeeds immediately!). Initializing the producer's `empty_phase` to `1` avoids any `if k >= num_stages` branch inside the hot loop:

```python
# Producer (elected thread in TMA warp):
#   1. Wait until stage slot is free: mbarrier_wait(empty_mbar[stage], prod_phase)
#   2. Arm expected byte count:      mbarrier_expect_tx(full_mbar[stage], bytes_A + bytes_B)
#   3. Issue TMA A and TMA B bound to full_mbar[stage]
#   4. Advance stage = (stage + 1) % num_stages; if stage == 0: prod_phase ^= 1
```

## TMEM Allocation, Single-Thread `tcgen05.mma`, and Epilogue

Before entering the $K$-loop, warp 0 allocates the TMEM accumulator columns (`128` columns for a `128x128` FP32 accumulator tile) and broadcasts the resulting TMEM base address via SMEM:

1. **Allocate**: `tmem_alloc = tcgen05.TmemAllocator(smem_tmem_ptr)` reserves `num_tmem_cols = 128` columns, followed by `cute.arch.sync_threads()`.
2. **Accumulate**: On `k_tile == 0`, the MMA issuer sets `tiled_mma.set(tcgen05.Field.ACCUMULATE, False)` so `tcgen05.mma` overwrites TMEM without reading uninitialized garbage. For `k_tile >= 1`, it sets `ACCUMULATE = True`.
3. **Commit SMEM Release**: Because `tcgen05.mma` executes asynchronously after the single thread issues it, the issuer calls `tcgen05.commit(empty_mbar[stage])` to signal `empty_mbar[stage]` only when the Tensor Core has finished reading SMEM for that stage.
4. **Epilogue Readback**: After the final $K$-tile's `tcgen05.commit(mma_done_mbar)` completes, all 128 threads partition the TMEM tensor with `thr_tmem_copy = cute.make_tiled_copy_t2r(...)`, execute `tcgen05.ld` (`cute.copy(tmem_load_atom, tCtAcc, tCrAcc)`), cast FP32 $\to$ BF16 in registers, and store to `c_gmem`. Finally, warp 0 calls `tmem_alloc.free(tmem_ptr)`.

> [!WARNING]
> Forgetting `tiled_mma.set(tcgen05.Field.ACCUMULATE, False)` on the first $K$-tile (`k_tile == 0`) leaves whatever stale values previous CTAs wrote into those TMEM columns—producing silent numerical corruption that passes small unit tests when TMEM happens to be zero-initialized at kernel launch.

## Complete Annotated CuTe DSL Blackwell GEMM Skeleton

The following `@cute.kernel` ties together the TMEM lifecycle, `mbarrier` ring buffer, TMA producer, single-thread `tcgen05.mma`, and TMEM-to-GMEM epilogue for a `128x128x64` CTA tile:

```python
@cute.kernel
def blackwell_gemm_kernel(
    tiled_mma: cute.TiledMma,
    tma_a_atom: cute.CopyAtom, tma_a: cute.Tensor,
    tma_b_atom: cute.CopyAtom, tma_b: cute.Tensor,
    c_gmem: cute.Tensor,
    a_smem_layout: cute.Layout,
    b_smem_layout: cute.Layout,
    num_stages: cutlass.Constexpr[int],
):
    tidx, _, _ = cute.arch.thread_idx()
    bidx, bidy, _ = cute.arch.block_idx()
    warp_idx = cute.arch.warp_idx()
    warp_idx = cute.arch.make_warp_uniform(warp_idx)

    # Shared memory allocation for A/B ring buffer + mbarriers + TMEM handle
    smem = cutlass.utils.SmemAllocator()
    sA = smem.allocate_tensor(tma_a.element_type, a_smem_layout, byte_alignment=1024)
    sB = smem.allocate_tensor(tma_b.element_type, b_smem_layout, byte_alignment=1024)
    full_mbar = smem.allocate_array(cutlass.Int64, num_stages)
    empty_mbar = smem.allocate_array(cutlass.Int64, num_stages)
    mma_done_mbar = smem.allocate_array(cutlass.Int64, 1)
    tmem_addr_smem = smem.allocate_array(cutlass.Int32, 1)

    # Initialize mbarriers (1-thread arrivals) and allocate 128 TMEM columns
    if warp_idx == 0 and cute.arch.elect_one():
        for s in cutlass.range_constexpr(num_stages):
            cute.arch.mbarrier_init(full_mbar[s], 1)
            cute.arch.mbarrier_init(empty_mbar[s], 1)
        cute.arch.mbarrier_init(mma_done_mbar[0], 1)
    tmem_alloc = tcgen05.TmemAllocator(tmem_addr_smem)
    if warp_idx == 0:
        tmem_alloc.allocate(128)
    cute.arch.sync_threads()

    # Partition GMEM tiles for this CTA (bidx -> M tile, bidy -> N tile)
    gA = cute.local_tile(tma_a, (128, 64), (bidx, None))      # [128, 64, num_k_tiles]
    gB = cute.local_tile(tma_b, (128, 64), (bidy, None))      # [128, 64, num_k_tiles]
    gC = cute.local_tile(c_gmem, (128, 128), (bidx, bidy))    # [128, 128]
    num_k_tiles = cute.size(gA, mode=[2])

    # TMEM accumulator fragment (lives in TMEM, not registers!)
    thr_mma = tiled_mma.get_slice(0)
    tCrA = thr_mma.make_fragment_A(sA)
    tCrB = thr_mma.make_fragment_B(sB)
    tCtAcc = thr_mma.make_fragment_C(cute.make_layout((128, 128)))
    tCtAcc.iterator = tmem_alloc.get_ptr(cutlass.Float32)

    tx_bytes = cute.size_in_bytes(tma_a.element_type, cute.select(a_smem_layout, [0, 1, 2])) + \
               cute.size_in_bytes(tma_b.element_type, cute.select(b_smem_layout, [0, 1, 2]))

    # Warp 0: TMA Producer
    if warp_idx == 0 and cute.arch.elect_one():
        stage, prod_phase = 0, 1
        for k in range(num_k_tiles):
            cute.arch.mbarrier_wait(empty_mbar[stage], prod_phase)
            cute.arch.mbarrier_expect_tx(full_mbar[stage], tx_bytes)
            cute.copy(tma_a_atom, gA[None, None, k], sA[None, None, None, stage], mbar_ptr=full_mbar[stage])
            cute.copy(tma_b_atom, gB[None, None, k], sB[None, None, None, stage], mbar_ptr=full_mbar[stage])
            stage = (stage + 1) % num_stages
            if stage == 0:
                prod_phase ^= 1

    # Warp 1: Single-thread tcgen05.mma Issuer
    if warp_idx == 1 and cute.arch.elect_one():
        stage, cons_phase = 0, 0
        for k in range(num_k_tiles):
            cute.arch.mbarrier_wait(full_mbar[stage], cons_phase)
            tiled_mma.set(tcgen05.Field.ACCUMULATE, k > 0)
            for k_blk in cutlass.range_constexpr(cute.size(tCrA, mode=[2])):
                cute.gemm(tiled_mma, tCtAcc, tCrA[None, None, k_blk, stage], tCrB[None, None, k_blk, stage], tCtAcc)
                tiled_mma.set(tcgen05.Field.ACCUMULATE, True)
            tcgen05.commit(empty_mbar[stage])
            stage = (stage + 1) % num_stages
            if stage == 0:
                cons_phase ^= 1
        tcgen05.commit(mma_done_mbar[0])

    # All 128 threads: Wait for MMA completion, read TMEM -> RMEM -> GMEM
    cute.arch.mbarrier_wait(mma_done_mbar[0], 0)
    tmem_load_atom = cute.make_copy_atom(tcgen05.Ld32x32bOp(tcgen05.Repetition.x16), cutlass.Float32)
    tiled_t2r = tcgen05.make_tmem_copy(tmem_load_atom, tCtAcc)
    thr_t2r = tiled_t2r.get_slice(tidx)

    tDtAcc = thr_t2r.partition_S(tCtAcc)
    tDrAcc = cute.make_fragment_like(thr_t2r.partition_D(gC), cutlass.Float32)
    cute.copy(tiled_t2r, tDtAcc, tDrAcc)

    tDrOut = cute.make_fragment_like(tDrAcc, c_gmem.element_type)
    tDrOut.store(tDrAcc.load().to(c_gmem.element_type))
    cute.copy(tDrOut, thr_t2r.partition_D(gC))

    cute.arch.sync_threads()
    if warp_idx == 0:
        tmem_alloc.free(tmem_addr_smem)
```

When profiling this kernel with Nsight Compute (`ncu --set full`) on a B200, inspect three counters to verify hardware saturation:
- `sm__pipe_tensor_op_hmma_cycles_active.avg.pct_of_peak_sustained_elapsed`: should exceed $85\%$ for large $M, N, K$.
- `sm__sass_inst_executed_op_tmem.sum`: confirms `tcgen05.ld` epilogue readbacks are vectorized (`x16` or `x32` repetition) rather than scalarized.
- `smsp__warp_issue_stalled_barrier_per_warp_active`: if high on Warp 1 (`full_mbar`), increase `num_stages` (up to SMEM capacity of 227 KB) or switch to 2-SM `CtaGroup.TWO` to halve $B$ operand traffic.
