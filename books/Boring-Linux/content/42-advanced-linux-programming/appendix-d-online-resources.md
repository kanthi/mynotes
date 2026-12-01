---
title: 'Appendix D: Online Resources'
---

# Appendix D: Online Resources

Authoritative primary documentation is the fastest way to verify syscall semantics, edge-case `errno` codes, compiler flags, and kernel behavior.

## Linux Manual Pages and System Calls

- **[Linux man-pages online (man7.org)](https://man7.org/linux/man-pages/):** Complete HTML renderings of Sections 1–8 from the upstream Linux `man-pages` project, including [Section 2 (System Calls)](https://man7.org/linux/man-pages/dir_section_2.html), [Section 3 (Library Calls)](https://man7.org/linux/man-pages/man3/), and [man-pages(7) conventions](https://man7.org/linux/man-pages/man7/man-pages.7.html).
- **Local offline manuals:** Install `manpages-dev` and `manpages-posix-dev` on Debian/Ubuntu (`sudo apt install manpages-dev manpages-posix-dev`) so `man 2 open` and `man 3 pthread_create` work offline.

## Linux Kernel Documentation

- **[The Linux Kernel Documentation (docs.kernel.org)](https://docs.kernel.org/):** Official rendered kernel documentation tree, including the [User's and Administrator's Guide](https://docs.kernel.org/admin-guide/index.html), [Memory Management](https://docs.kernel.org/mm/index.html), [Filesystems](https://docs.kernel.org/filesystems/index.html), [Networking](https://docs.kernel.org/networking/index.html), and [Kernel Development Tools](https://docs.kernel.org/dev-tools/index.html).

## GNU Toolchain Documentation

- **[GCC Online Documentation — Overall Options](https://gcc.gnu.org/onlinedocs/gcc/Overall-Options.html)** and **[GCC Debugging Options](https://gcc.gnu.org/onlinedocs/gcc/Debugging-Options.html):** Authoritative reference for GCC warnings, optimization levels, sanitizers, and DWARF debug output.
- **GNU Make, GDB, and glibc Info Manuals:** Available locally via `info make`, `info gdb`, and `info libc` after installing `glibc-doc` and `gdb-doc`.

## Community and Reading Companions

- **POSIX.1-2024 (IEEE Std 1003.1):** The formal standard defining portable UNIX system interfaces (`fork`, `pthread_*`, `fcntl`, `sigaction`, `shm_open`).
- **Related tracks in Boring Linux:** Continue into [ELF: A Complete Technical Reference](../41-elf-a-complete-technical-reference-for-systems-programmers/00-introduction.md), [Virtual Memory and Paging](../37-a-complete-guide-to-virtual-memory-allocators-paging-and-performance-in-the-modern-linux-kernel/index.md), and [Linux Performance Engineering](../34-linux-performance-engineering-and-server-benchmarking/index.md).
