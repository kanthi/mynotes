---
title: 'glibc vs. musl: Choosing Your C Standard Library'
---

# glibc vs. musl: Choosing Your C Standard Library

Every dynamically linked C, C++, and most Rust or Python binaries on a Linux system depend on the C standard library (`libc`) at runtime. For a distribution builder, choosing between the **GNU C Library (`glibc`)** and **musl libc (`musl`)** is a foundational architectural decision that affects binary compatibility, static linking, memory usage, DNS resolution, and security surface.

## Architectural Philosophy and Binary Layout

**glibc** prioritizes broad POSIX/GNU extension compatibility, maximum single-thread throughput via architecture-specific SIMD assembly, and backwards binary compatibility across decades of releases. It splits functionality across multiple shared objects (`libc.so.6`, `libm.so.6`, `libpthread.so.0`—now merged into `libc.so.6` since glibc 2.34—and `ld-linux-x86-64.so.2`), plus loadable Name Service Switch plugins (`libnss_files.so.2`, `libnss_dns.so.2`, `libnss_systemd.so.2`).

**musl** prioritizes strict POSIX/ISO C conformance, minimal code size, clean static linking, and a single-file runtime. In musl, the C library, math library, pthreads, `dlopen`, and dynamic linker are compiled into **one shared object** (`/lib/ld-musl-x86_64.so.1`, with `/usr/lib/libc.so` symlinked to it). Empty stub archives exist for `-lm`, `-lpthread`, and `-ldl` solely so standard compiler flags work unchanged.

| Dimension | glibc (2.39–2.41) | musl (1.2.5+) |
| :--- | :--- | :--- |
| **License** | LGPLv2.1+ | MIT |
| **Base footprint** | ~10–15 MiB (with locale archives & NSS) | ~600–800 KiB (`libc.musl-x86_64.so.1`) |
| **Symbol versioning** | Yes (`GLIBC_2.2.5`, `GLIBC_2.38`, etc.) | No |
| **Static linking** | Discouraged; `getaddrinfo`/`dlopen` fail or require `glibc` runtime | First-class; produces fully self-contained binaries |
| **Default thread stack** | `8 MiB` (`RLIMIT_STACK`) | `128 KiB` |
| **Locale & iconv** | Full `localedef` database, hundreds of encodings | UTF-8 native; minimal locale support |
| **ABI stability** | Forward-compatible across versions | Stable ABI; `time64` on 32-bit arches since 1.2.0 |

## Behavioral Differences That Break Production Code

Switching between `glibc` and `musl` exposes subtle behavioral differences that rarely show up in unit tests on a developer laptop.

### 1. Thread Stack Size (`8 MiB` vs. `128 KiB`)

glibc allocates `8 MiB` of virtual address space per `pthread` by default, whereas musl allocates `128 KiB` (plus a guard page). Deeply recursive parsers, C++ AST traversals, Rust `rustc`/LLVM builds, or functions with large stack-allocated arrays (`char buf[262144]`) run fine on glibc and immediately `SIGSEGV` on musl.

```c
#include <pthread.h>
#include <stdio.h>

static void *worker(void *arg) {
    pthread_attr_t attr;
    size_t stacksize = 0;
    pthread_getattr_np(pthread_self(), &attr);
    pthread_attr_getstacksize(&attr, &stacksize);
    printf("Default pthread stack: %zu KiB\n", stacksize / 1024);
    pthread_attr_destroy(&attr);
    return NULL;
}

int main(void) {
    pthread_t t;
    pthread_create(&t, NULL, worker, NULL);
    pthread_join(t, NULL);
    return 0;
}
```

Compile and compare on both platforms, or patch applications built for musl to pass `pthread_attr_setstacksize(&attr, 2 * 1024 * 1024)` (or link with `-Wl,-z,stack-size=2097152` for main/default thread adjustments).

### 2. Memory Allocator (`ptmalloc2` vs. `mallocng`)

glibc uses `ptmalloc2` with per-thread **arenas** to eliminate lock contention across CPU cores, trading higher RSS memory overhead for multi-threaded allocation speed.

musl 1.2+ uses `mallocng`, a hardened slab-like allocator designed to minimize metadata corruption and virtual memory fragmentation. While `mallocng` is compact and resistant to heap exploitation, it uses a coarser lock on shared slots. Multi-threaded allocation-heavy workloads (such as Ruby, Python, or C++ services) can experience significant lock contention on musl unless linked against `mimalloc` or `jemalloc` (`LD_PRELOAD=/usr/lib/libmimalloc.so.2`).

### 3. DNS Resolution and `/etc/resolv.conf`

glibc delegates name resolution through `/etc/nsswitch.conf` (`files`, `dns`, `myhostname`, `resolve` for `systemd-resolved`), queries nameservers sequentially, and caches or integrates with local stub resolvers.

musl ignores `/etc/nsswitch.conf` completely (except for checking `/etc/hosts` before DNS). It sends UDP queries to **all** nameservers listed in `/etc/resolv.conf` in parallel and accepts the first valid response.

> [!WARNING]
> In Kubernetes or multi-homed environments, musl's parallel DNS queries can return `NXDOMAIN` from an internal/fallback nameserver faster than a primary nameserver responds, causing intermittent DNS failures. Furthermore, musl only supports TCP fallback and `ndots` (introduced in 1.1.x/1.2.x), and does not support mDNS (`.local`) via NSS plugins without a local caching forwarder like `dnsmasq` or `unbound`.

### 4. `glibc` Symbol Versioning and Proprietary Binaries

glibc tags every exported symbol with a minimum version (`memcpy@GLIBC_2.14`). A binary compiled on Ubuntu 24.04 (`glibc 2.39`) will not run on Debian 11 (`glibc 2.31`) if it references `GLIBC_2.34` or `GLIBC_2.38` symbols. However, binaries compiled on older glibc always run on newer glibc.

musl does not implement GNU symbol versioning or glibc-private symbols (`__libc_start_main` internal signatures, `mallinfo2`, `backtrace()`). Consequently:
- **Proprietary Linux binaries** (NVIDIA CUDA/driver user-space libraries, Steam, commercial database agents, prebuilt Go binaries with `CGO_ENABLED=1`) are almost universally linked against `glibc` and will fail on musl with `Error relocating ...: symbol not found`.
- Compatibility shims like `gcompat` can bridge simple binaries, but complex ecosystems (CUDA, Electron, glibc-linked JVMs) remain poorly supported on musl.

## Static Linking: Why musl Dominates Containers and Single-Binary Appliances

If you statically link a C program against `glibc` (`gcc -static app.c`), the linker emits a warning:

```text
warning: Using 'getaddrinfo' in statically linked applications requires at runtime the shared libraries from the glibc version used for linking
```

Because `glibc` dynamically `dlopen()`s `libnss_*.so` at runtime, a "static" glibc binary still fails or crashes if moved to a different glibc version or an empty `FROM scratch` container.

With `musl` (`musl-gcc -static app.c` or inside a musl-native distro), `getaddrinfo()` and `pthread` are compiled directly into the binary with zero `dlopen()` dependencies, producing a 100% self-contained ELF binary that runs on any Linux kernel matching its syscall requirements.

## Decision Matrix for Distribution Builders

- **Choose `glibc`** when building a general-purpose desktop, workstation, HPC/AI (CUDA/ROCm), or enterprise server distribution where third-party binary compatibility, locale richness, NSS/SSSD/LDAP integration, and out-of-the-box multi-threaded `malloc` performance matter most.
- **Choose `musl`** when building minimal container base images, immutable embedded appliances, static-binary toolchains, security-hardened microVMs, or edge routers where a sub-megabyte base footprint, clean static linking, and a small auditable C library outweigh proprietary binary compatibility.
