---
title: Advanced Linux Programming
---

# Advanced Linux Programming

This track teaches **C systems programming directly against the Linux kernel and POSIX APIs**. While earlier parts of Boring Linux focus on operating and administering Linux hosts, this track steps inside user-space C programs to master the toolchain, process and thread lifecycles, interprocess communication, devices, `/proc`, raw system calls, inline assembly, security boundaries, and low-level I/O.

## Structure of This Track

### Part I: Advanced UNIX Programming with Linux

| Chapter | File | Focus |
|---------|------|-------|
| Chapter 1 | [Getting Started](01-getting-started.md) | Emacs/editor workflow, GCC compilation flags, GNU Make, and GDB debugging |
| Chapter 2 | [Writing Good GNU/Linux Software](02-writing-good-gnu-linux-software.md) | `getopt_long`, stdio streams, exit codes, environment variables, `mkstemp`, shared libraries |
| Chapter 3 | [Processes](03-processes.md) | `fork`, `exec*`, signals (`sigaction`), `waitpid`, zombies, and process termination |
| Chapter 4 | [Threads](04-threads.md) | POSIX Threads (`pthreads`), cancellation, thread-specific data, mutexes, semaphores, condition variables |
| Chapter 5 | [Interprocess Communication (IPC)](05-interprocess-communication.md) | Shared memory, process semaphores, `mmap`, pipes/FIFOs, and `AF_UNIX`/`AF_INET` sockets |

### Part II: Mastering Linux

| Chapter | File | Focus |
|---------|------|-------|
| Chapter 6 | [Devices](06-devices.md) | Character vs. block devices, major/minor numbers, `/dev` special files, and `ioctl` |
| Chapter 7 | [The `/proc` File System](07-the-proc-file-system.md) | Inspecting kernel and per-process runtime state programmatically from `/proc` |
| Chapter 8 | [Linux System Calls](08-linux-system-calls.md) | `strace`, `fcntl` locks, `fsync`/`fdatasync`, `mlock`, `mprotect`, `sendfile`, and `sysinfo` |
| Chapter 9 | [Inline Assembly Code](09-inline-assembly-code.md) | GCC extended `asm` syntax, constraints, clobbers, volatile semantics, and when to avoid it |
| Chapter 10 | [Security](10-security.md) | Real/effective/saved UIDs & GIDs, setuid hazards, permissions, race conditions, and safe C |
| Chapter 11 | [A Sample GNU/Linux Application](11-sample-gnu-linux-application.md) | Complete modular web-based system monitor combining sockets, `fork`, `dlopen`, and `/proc` |

### Part III: Appendixes

| Appendix | File | Focus |
|----------|------|-------|
| Appendix A | [Other Development Tools](appendix-a-other-development-tools.md) | Static analyzers, AddressSanitizer/Valgrind, `gprof`, and `perf` profiling |
| Appendix B | [Low-Level I/O](appendix-b-low-level-io.md) | Unbuffered file descriptors (`open`, `read`, `write`, `lseek`), short writes, and `readv`/`writev` |
| Appendix C | [Table of Signals](appendix-c-table-of-signals.md) | Quick-reference table of standard Linux signals, numbers, default actions, and catchability |
| Appendix D | [Online Resources](appendix-d-online-resources.md) | Authoritative Linux manual pages, kernel docs, POSIX specs, and GNU toolchain references |
