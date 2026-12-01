---
title: 'Chapter 9: Inline Assembly Code'
---

# Chapter 9: Inline Assembly Code

GCC's **extended inline assembly** lets you embed CPU-specific instructions directly inside C functions while letting the compiler handle register allocation, stack frames, and calling conventions.

> [!NOTE]
> Modern GCC and Clang auto-vectorize loops and provide portable **compiler builtins** (`__builtin_clz`, `__builtin_popcount`, `<stdatomic.h>`, `<immintrin.h>`). Reach for inline assembly only when no portable C intrinsic exists—such as reading hardware cycle counters, issuing raw syscalls in a `nostdlib` binary, or emitting specialized architecture barriers.

## GCC Extended `asm` Syntax

```c
asm volatile (
    "assembly template"
    : output operands   /* optional */
    : input operands    /* optional */
    : clobber list      /* optional */
);
```

- **AT&T syntax (GCC default on x86-64):** Source operand comes **first**, destination comes **second**, registers have `%%` prefixes inside extended `asm`, and immediates have `$` prefixes (e.g., `addq %1, %0`).
- **`volatile`:** Prevents GCC from deleting, hoisting, or deduplicating the `asm` block when its side effects are invisible to the optimizer (such as reading a hardware timestamp counter or writing MMIO).

### Common Operand Constraints

| Constraint | Meaning |
|------------|---------|
| `"=r"` | Write-only output in any general-purpose register |
| `"+r"` | Read-write operand in a general-purpose register |
| `"r"` | Read-only input in any general-purpose register |
| `"a"`, `"d"`, `"c"` | Specific x86 registers (`rax`, `rdx`, `rcx`) |
| `"m"` | Memory operand |
| `"memory"` (clobber) | Compiler memory barrier: prevents reordering loads/stores across the `asm` |
| `"cc"` (clobber) | Instruction modifies CPU condition flags (`EFLAGS`) |

## Worked Example 1: Reading the x86-64 Hardware Cycle Counter (`rdtsc`)

`rdtsc` writes the 64-bit Time Stamp Counter into `edx:eax` (high 32 bits in `edx`, low 32 bits in `eax`):

```c
#include <stdint.h>
#include <stdio.h>

#if defined(__x86_64__)
static inline uint64_t read_tsc(void) {
    uint32_t lo, hi;
    __asm__ __volatile__ (
        "rdtsc"
        : "=a"(lo), "=d"(hi)
    );
    return ((uint64_t)hi << 32) | lo;
}
#endif

int main(void) {
#if defined(__x86_64__)
    uint64_t t0 = read_tsc();
    volatile int sum = 0;
    for (int i = 0; i < 1000; i++) sum += i;
    uint64_t t1 = read_tsc();
    printf("Loop elapsed: %lu CPU cycles\n", (unsigned long)(t1 - t0));
#else
    printf("Non-x86_64 architecture: use clock_gettime(CLOCK_MONOTONIC)\n");
#endif
    return 0;
}
```

## Worked Example 2: Compiler Optimization Barrier (`asm volatile ("" ::: "memory")`)

When benchmarking micro-loops, GCC often eliminates dead calculations completely. A zero-instruction inline assembly barrier forces the compiler to materialize a value without emitting a single extra CPU instruction:

```c
static inline void do_not_optimize(void *ptr) {
    __asm__ __volatile__ ("" : : "g"(ptr) : "memory");
}
```

## Pitfalls to Avoid

1. **Forgetting clobbers:** If your assembly modifies a register or memory not listed in outputs or clobbers, GCC may keep stale cached values in registers, causing silent miscompilation under `-O2`.
2. **Breaking portability:** Wrap inline assembly in `#if defined(__x86_64__)` / `#elif defined(__aarch64__)` with a clean C fallback in `#else`.
3. **Inspecting generated assembly:** Always verify your inline `asm` with `gcc -O2 -S file.c -o -` or `objdump -d`.
