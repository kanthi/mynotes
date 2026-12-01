---
title: 'Appendix A: Other Development Tools'
---

# Appendix A: Other Development Tools

Beyond GCC, Make, and GDB, production C/C++ development on Linux relies on three families of diagnostic tools: **static analyzers** (catching bugs before execution), **dynamic memory and concurrency sanitizers** (catching undefined behavior and leaks at runtime), and **CPU/memory profilers** (pinpointing real bottlenecks).

## 1. Static Code Analysis

Static analyzers inspect source code and control-flow graphs without running the binary:

- **GCC Built-in Analyzer (`-fanalyzer`):** Detects double-frees, use-after-free, null pointer dereferences, file descriptor leaks, and tainted inputs directly during compilation:

```bash
gcc -std=c17 -Wall -Wextra -fanalyzer -c server.c
```

- **`cppcheck` & `clang-tidy`:** Catch subtle lifetime, shadowing, and portability defects across whole C/C++ codebases:

```bash
cppcheck --enable=all --inconclusive --std=c17 src/
clang-tidy src/*.c -- -std=c17 -Iinclude
```

## 2. Detecting Dynamic Memory Errors

### Compiler Sanitizers (Fastest for Daily Development)

GCC and Clang ship instrumentation sanitizers with only ~2x CPU overhead (far faster than Valgrind):

| Flag | What It Catches |
|------|-----------------|
| `-fsanitize=address` (ASan) | Heap/stack/global buffer overflows, use-after-free, double-free, memory leaks (LSan) |
| `-fsanitize=undefined` (UBSan) | Signed integer overflow, null/misaligned dereferences, out-of-bounds shifts |
| `-fsanitize=thread` (TSan) | Data races and lock-order inversions in Pthreads code (cannot combine with ASan) |

```bash
gcc -std=c17 -g -O1 -fsanitize=address,undefined -fno-omit-frame-pointer app.c -o app_asan
./app_asan
```

### Valgrind `memcheck` (No Recompilation Required)

Valgrind runs unmodified ELF binaries on a synthetic CPU, catching uninitialized memory reads (which ASan does not catch) and tracking every leaked byte:

```bash
valgrind --leak-check=full --show-leak-kinds=all --track-origins=yes ./app
```

## 3. Application Profiling

### `perf` (Modern Linux Sampling Profiler)

`perf` uses hardware Performance Monitoring Units (PMUs) to sample call stacks with minimal overhead on optimized (`-O2 -g -fno-omit-frame-pointer`) binaries:

```bash
# Record call graphs at 999 Hz for a command
perf record -F 999 -g -- ./app

# Inspect interactive flat and call-graph profile
perf report

# High-level hardware counter summary (IPC, cache misses, branch misses)
perf stat ./app
```

### `gprof` (Classic Instrumented Call-Graph Profiler)

Compile and link with `-pg`, execute the binary to produce `gmon.out`, and analyze with `gprof`:

```bash
gcc -std=c17 -O2 -pg app.c -o app_prof
./app_prof
gprof ./app_prof gmon.out | head -n 30
```

Prefer `perf` for multithreaded code, shared libraries, and kernel-time attribution, as `gprof` measures only single-threaded user-space time.
