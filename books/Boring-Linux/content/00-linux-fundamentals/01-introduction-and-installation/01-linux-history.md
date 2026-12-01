---
title: 'Chapter 1: Linux History'
---

# Chapter 1: Linux History

Understanding Linux starts with a 55-year lineage: **Unix (1969)** established the design philosophy, the **GNU Project (1983)** built the free userland toolchain, and **Linus Torvalds (1991)** wrote the missing kernel that fused everything into a complete operating system.

## From Bell Labs Unix (1969) to POSIX

In 1969, Ken Thompson and Dennis Ritchie at AT&T Bell Labs created **Unix** on a DEC PDP-7 and rewrote it in **C** in 1973, making it the first widely portable operating system. Unix established enduring ideas you still use every day on Linux:

- Hierarchical filesystem rooted at `/` with "everything is a file."
- Small, single-purpose programs composed with text pipes (`|`).
- Multi-user permissions, process isolation, and shell scripting.

As commercial Unix vendors diverged in the 1980s (System V vs. BSD), IEEE standardized the common programming and shell interface as **POSIX** (Portable Operating System Interface).

## The GNU Project (1983)

In 1983, Richard Stallman launched the **GNU Project** ("GNU's Not Unix") to build a completely free Unix-compatible operating system. Over the next decade, GNU produced the core userland that powers Linux systems today:

- **GCC** (GNU Compiler Collection) and **GDB** (GNU Debugger)
- **glibc** (GNU C Library)
- **Bash** (Bourne Again Shell) and **GNU Coreutils** (`ls`, `cp`, `mv`, `cat`, `sort`, `grep`, `sed`)

By 1991, GNU had nearly an entire operating system—except a production-ready kernel (GNU Hurd was still unfinished).

## The Linux Kernel (1991) and Modern Ecosystem

In August 1991, Finnish computer science student **Linus Torvalds** announced a hobby Unix-like kernel for Intel 386 PCs on `comp.os.minix`. He licensed **Linux** under the **GNU GPLv2**, allowing developers worldwide to pair the Linux kernel with GNU userland tools (forming **GNU/Linux**).

Today, Linux powers virtually all top-500 supercomputers, the majority of cloud servers and Kubernetes clusters, Android smartphones, routers, and embedded devices—developed collaboratively by thousands of engineers across hundreds of companies on a predictable ~9-week kernel release cadence.
