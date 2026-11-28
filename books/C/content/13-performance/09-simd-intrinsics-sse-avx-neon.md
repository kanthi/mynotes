# Portable SIMD Intrinsics: SSE, AVX2, and ARM NEON

Modern CPUs execute arithmetic across **wide vector registers** in a single instruction: 128-bit **SSE** and **ARM NEON** hold 4 `float`s, while 256-bit **AVX2** holds 8 `float`s (or 32 `uint8_t`s). Compilers try to auto-vectorize plain `for` loops (see [Advanced Optimization](04-advanced-optimization.md) and [`restrict` and Aliasing](07-restrict-and-aliasing.md)), but pointer aliasing, horizontal reductions, or target-flag conservatism often force the compiler back to scalar code. C **SIMD intrinsics** let you map algorithms directly onto vector hardware while keeping a portable scalar fallback.

![SIMD vector loop partitioning an array into aligned full-width vector chunks for AVX2 or NEON followed by a scalar tail loop for remaining elements](../../images/diagram-c-simd-vector-tail.svg)

## ISA Register Widths and Headers

| Architecture | Instruction Set | Header | Register Type (float) | Lanes (`float`) | Alignment (for aligned load) |
|--------------|-----------------|--------|-----------------------|-----------------|------------------------------|
| x86-64 | SSE2 / SSE4.1 | `<xmmintrin.h>` / `<smmintrin.h>` | `__m128` | 4 | 16 bytes |
| x86-64 | AVX2 + FMA | `<immintrin.h>` | `__m256` | 8 | 32 bytes |
| AArch64 | ARM NEON (ASIMD) | `<arm_neon.h>` | `float32x4_t` | 4 | 16 bytes (unaligned `vld1q` also fast) |

> [!NOTE]
> On x86-64, `<immintrin.h>` is the umbrella header covering MMX, SSE through SSE4.2, AVX, AVX2, FMA, and AVX-512. On AArch64 (`arm64`), NEON is baseline in the ABI, so `<arm_neon.h>` compiles without extra `-m` flags.

## Alignment in C17/C23 and Safe Loads

Using aligned vector loads (`_mm256_load_ps`) on an unaligned address triggers a hardware fault (`#GP` / `SIGSEGV`). You have two safe patterns:

1. **Unaligned load intrinsics** (`_mm256_loadu_ps`, `_mm_loadu_ps`, `vld1q_f32`): safe on any address, and on modern Intel/AMD/Apple/ARM CPUs they run at full speed whenever the data does not straddle a 64-byte cache-line boundary.
2. **Explicitly aligned allocations**: use `alignas(32)` (C23 `alignas`, C17 `<stdalign.h>`) for stack/static buffers, and `aligned_alloc(32, bytes)` for heap buffers.

> [!IMPORTANT]
> C17/C23 requires the `size` argument to `aligned_alloc(alignment, size)` to be an **integer multiple of `alignment`** (for example, round up `((n * sizeof(float) + 31) / 32) * 32`). Passing a non-multiple is undefined behavior on some `libc` implementations and fails with `EINVAL` on others.

Never cast `const float *` directly to `const __m256 *` and dereference it: besides alignment risks, dereferencing an incompatible pointer type violates C's strict aliasing rule (unless using intrinsics or `__attribute__((may_alias))`). Always use `_mm256_load_ps` / `_mm256_loadu_ps` / `vld1q_f32`.

## The Vector Loop + Scalar Tail Pattern

Real inputs rarely have a length divisible by 4 or 8. Reading past the end of `a[n]` with a full vector load risks reading unmapped memory across a page boundary (`SIGSEGV`) and trips AddressSanitizer. The universal pattern has two stages:

1. **Vector loop**: `for (; i + W <= n; i += W)` processes full `W`-lane chunks with zero branches.
2. **Scalar tail**: `for (; i < n; i++)` finishes the remaining $0 \le n \bmod W < W$ elements cleanly.

### Complete Portable Dot Product (AVX2 + FMA, ARM NEON, and Scalar)

```c
/* simd_dot.c */
#include <math.h>
#include <stdalign.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>

#if defined(__AVX2__)
#include <immintrin.h>
#elif defined(__ARM_NEON) || defined(__aarch64__)
#include <arm_neon.h>
#endif

static float dot_scalar(const float *a, const float *b, size_t n) {
    float sum = 0.0f;
    for (size_t i = 0; i < n; i++) {
        sum += a[i] * b[i];
    }
    return sum;
}

static float dot_simd(const float *a, const float *b, size_t n) {
    size_t i = 0;
#if defined(__AVX2__)
    __m256 acc = _mm256_setzero_ps();
    for (; i + 8 <= n; i += 8) {
        __m256 va = _mm256_loadu_ps(a + i);
        __m256 vb = _mm256_loadu_ps(b + i);
#ifdef __FMA__
        acc = _mm256_fmadd_ps(va, vb, acc);
#else
        acc = _mm256_add_ps(acc, _mm256_mul_ps(va, vb));
#endif
    }
    /* Horizontal sum of 8 floats in acc -> 1 float */
    __m128 lo = _mm256_castps256_ps128(acc);
    __m128 hi = _mm256_extractf128_ps(acc, 1);
    __m128 s128 = _mm_add_ps(lo, hi);
    __m128 shuf = _mm_movehdup_ps(s128);
    __m128 sums = _mm_add_ps(s128, shuf);
    shuf = _mm_movehl_ps(shuf, sums);
    sums = _mm_add_ss(sums, shuf);
    float total = _mm_cvtss_f32(sums);
#elif defined(__ARM_NEON) || defined(__aarch64__)
    float32x4_t acc = vdupq_n_f32(0.0f);
    for (; i + 4 <= n; i += 4) {
        float32x4_t va = vld1q_f32(a + i);
        float32x4_t vb = vld1q_f32(b + i);
        acc = vfmaq_f32(acc, va, vb);
    }
    float total = vaddvq_f32(acc); /* AArch64 horizontal add across 4 lanes */
#else
    float total = 0.0f;
#endif
    for (; i < n; i++) {
        total += a[i] * b[i]; /* scalar tail handles n % W remaining items */
    }
    return total;
}

int main(void) {
    const size_t n = 19; /* intentionally not a multiple of 4 or 8 */
    const size_t bytes = ((n * sizeof(float) + 31) / 32) * 32;
    float *a = aligned_alloc(32, bytes);
    float *b = aligned_alloc(32, bytes);
    if (!a || !b) {
        free(a);
        free(b);
        return 1;
    }

    for (size_t i = 0; i < n; i++) {
        a[i] = (float)(i + 1);
        b[i] = 0.5f;
    }

    float ref = dot_scalar(a, b, n);
    float simd = dot_simd(a, b, n);
#if defined(__AVX2__)
    const char *isa = "AVX2";
#elif defined(__ARM_NEON) || defined(__aarch64__)
    const char *isa = "ARM NEON";
#else
    const char *isa = "Scalar";
#endif
    printf("isa=%s n=%zu scalar=%.2f simd=%.2f diff=%.6f\n",
           isa, n, ref, simd, fabsf(ref - simd));

    free(a);
    free(b);
    return 0;
}
```

Compile and run:

```bash
# On x86-64 with AVX2 + FMA:
gcc -std=c17 -O2 -mavx2 -mfma -Wall -Wextra -Wpedantic simd_dot.c -lm -o simd_dot

# On AArch64 (NEON is enabled by default):
gcc -std=c17 -O2 -Wall -Wextra -Wpedantic simd_dot.c -lm -o simd_dot
./simd_dot
```

Verified output on AArch64 (`gcc 15.2`):

```text
isa=ARM NEON n=19 scalar=95.00 simd=95.00 diff=0.000000
```

## Runtime Dispatch vs Compile-Time Flags

Compiling the whole binary with `-mavx2 -mfma` causes `SIGILL` (illegal instruction) if shipped to an older x86-64 machine without AVX2. Two clean ways handle heterogeneous fleets:

1. **Function multi-versioning (`target` attribute)** or separate `.c` translation units compiled with `-mavx2 -mfma` vs baseline SSE2, selected once at startup via `__builtin_cpu_supports("avx2")` (GCC/Clang) or `getauxval(AT_HWCAP)` on Linux.
2. **SPMD tools** such as [ISPC](05-ispc-1-32-avx10-apx.md) when maintaining hand-written intrinsics across SSE, AVX2, AVX-512, and NEON becomes too costly.

## Common Pitfalls

1. **Floating-point non-associativity**: Vector accumulators add 4 or 8 partial sums in parallel (`(a0+a4) + (a1+a5) ...`) rather than strictly left-to-right, so `simd` and `scalar` sums can differ by a few ULPs on large arrays; compare with a tolerance (`fabsf(a - b) <= eps`), not `==`.
2. **Using `_mm256_hadd_ps` in the inner loop**: Horizontal adds are slow cross-lane instructions. Keep `acc` vertical inside the loop and reduce horizontally **once** after the loop finishes.
3. **Reading past `n` without a tail loop**: Rounding `n` up to a multiple of 8 without padding the allocation reads garbage or hits a guard page.
4. **Denormal float slowdowns**: Underflowing tiny floats (`1e-40f`) can trigger microcode assists on older x86 CPUs; enable FTZ/DAZ (`_MM_SET_FLUSH_ZERO_MODE`) in DSP/audio kernels when exact subnormal IEEE rounding is unnecessary.
5. **Single-accumulator latency bottleneck**: On CPUs with 4-cycle FMA latency and 2 FMA units/cycle, a single `acc` leaves 7/8 of execution slots idle; unrolling 2–4 independent accumulators (`acc0`, `acc1`, `acc2`, `acc3`) breaks loop-carried dependency chains on large arrays.

## Exercises

1. **Unrolled 4-accumulator AXPY / dot**: Modify `dot_simd` to accumulate into 4 independent vector registers (`acc0..acc3`) across `32` floats per iteration on AVX2 (or `16` on NEON), and benchmark against the 1-accumulator version on `n = 4,000,000` floats using [RDTSC/RDTSCP timing](08-rdtsc-rdtscp-timing.md).
2. **ASCII lowercase converter**: Implement `to_lower_simd(char *s, size_t n)` using 16-byte SSE2/NEON or 32-byte AVX2 byte comparisons (`'A' <= c && c <= 'Z'`) plus a scalar tail, and verify exact match against `tolower` over random ASCII + binary bytes.
3. **Runtime CPU dispatcher**: Split `dot_avx2` and `dot_sse2` into separate compilation units (`-mavx2 -mfma` vs baseline) and pick the implementation once via `__builtin_cpu_supports("avx2")`.
