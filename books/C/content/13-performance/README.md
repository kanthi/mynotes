# Module 13: Performance Optimization

## Overview

Performance optimization is a critical aspect of C programming, especially in resource-constrained environments and high-performance applications. This module covers techniques for analyzing, measuring, and improving the performance of C programs through profiling, algorithm optimization, memory management, and advanced optimization strategies.

## Learning Objectives

By the end of this module, you should be able to:
- Analyze program performance using profiling tools
- Identify and eliminate performance bottlenecks
- Optimize algorithms and data structures for better performance
- Manage memory efficiently to reduce overhead
- Apply compiler optimization techniques
- Understand the trade-offs between performance and other factors
- Implement caching strategies and algorithmic improvements
- Measure and benchmark performance improvements

## Chapters

1. **Performance Analysis** - Profiling tools, benchmarking techniques, and performance metrics
2. **Optimization Techniques** - Algorithm optimization, loop optimization, and code restructuring
3. **Memory Optimization** - Memory allocation strategies, cache optimization, and memory layout
4. **Advanced Optimization** - Compiler optimizations, vectorization, and parallel processing
5. **ISPC 1.32: AVX10.2, APX, and Zen 6 Targets** - SPMD vectorization with Intel's ISPC on current x86 targets
6. **Arena Allocators** - Bump-pointer allocation, alignment padding, scratch lifetimes, and the use-after-reset trap
7. **`restrict` and Aliasing** - Compiler optimization around non-overlapping pointers
8. **RDTSC and RDTSCP Timing** - Cycle-accurate microbenchmarking
9. **Portable SIMD Intrinsics: SSE, AVX2, and ARM NEON** - `<immintrin.h>`, `<arm_neon.h>`, alignment, and scalar tail loops

## Prerequisites

Before starting this module, you should have a solid understanding of:
- C programming fundamentals
- Data structures and algorithms
- Memory management concepts
- Basic understanding of computer architecture

## Key Concepts

- Profiling and performance measurement
- Algorithmic complexity analysis
- Memory hierarchy and cache optimization
- Compiler optimization flags and techniques
- Loop optimization and vectorization
- Memory allocation strategies
- Performance benchmarking
- Trade-offs between performance and maintainability
## Cache Locality Diagram & AoS vs. SoA Layout Lab

![CPU cache line layout comparing Array of Structs versus Struct of Arrays](../../images/diagram-c-cpu-cache-aos-vs-soa.svg)

Compare struct padding and cache-line density between poorly ordered structs and tightly packed SoA arrays:

```c
#include <stddef.h>
#include <stdio.h>

typedef struct { char tag; double x; char flag; } PaddedAoS;
typedef struct { double x; char tag; char flag; } TightAoS;

int main(void) {
    printf("sizeof(PaddedAoS) = %zu bytes
", sizeof(PaddedAoS));
    printf("sizeof(TightAoS)  = %zu bytes
", sizeof(TightAoS));
    printf("Elements per 64B cache line: Padded=%zu, Tight=%zu
",
           64 / sizeof(PaddedAoS), 64 / sizeof(TightAoS));
    return 0;
}
```
