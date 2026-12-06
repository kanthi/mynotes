---
title: 'Chapter 8: Linux System Calls'
---

# Chapter 8: Linux System Calls

A **system call** is the controlled transition from unprivileged user space (ring 3 on x86-64) into the Linux kernel (ring 0) to request services such as I/O, memory mapping, locking, or hardware telemetry. glibc wraps most syscalls in C functions that return `-1` on error and set thread-local `errno`.

## Tracing System Calls Live with `strace`

`strace` uses the `ptrace()` syscall to intercept and print every system call and signal for a process—indispensable for diagnosing missing files, permission errors, and unexpected hangs:

```bash
# Trace only file and network syscalls with microsecond timestamps and child processes
strace -f -tt -e trace=file,network ./my_server

# Summarize syscall counts and time spent in kernel per syscall
strace -c ls /usr/bin
```

## Essential Linux System Calls in Practice

### 1. Advisory File Locking with `fcntl()`

`fcntl(fd, F_SETLKW, &lock)` acquires POSIX byte-range advisory locks (`F_RDLCK` shared read lock, `F_WRLCK` exclusive write lock, `F_UNLCK` unlock). Locks are automatically released if the holding process crashes or closes the file.

```c
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int lock_whole_file(int fd, short lock_type) {
    struct flock fl;
    memset(&fl, 0, sizeof(fl));
    fl.l_type   = lock_type; // F_WRLCK, F_RDLCK, or F_UNLCK
    fl.l_whence = SEEK_SET;
    fl.l_start  = 0;
    fl.l_len    = 0;         // 0 means "to EOF"
    return fcntl(fd, F_SETLKW, &fl);
}
```

### 2. Crash-Safe Durability with `fsync()` and `fdatasync()`

`write()` only copies bytes into the kernel's **page cache**—a power loss seconds later can still lose your data!

- **`fsync(fd)`** flushes both dirty file data pages and inode metadata (mtime, size) to physical storage.
- **`fdatasync(fd)`** flushes dirty data pages and only metadata required to retrieve that data (skipping `mtime`/`atime` updates for higher throughput in databases and WALs).
- To make a newly created or renamed file durable, you must also `fsync()` its **parent directory**!

### 3. Locking Pages in RAM with `mlock()`

`mlock(addr, len)` pins virtual memory pages into physical RAM so the kernel never swaps them to disk—critical for **cryptographic keys** (preventing secrets from leaking to swap) and **real-time low-latency loops** (preventing major page faults). Always zero sensitive buffers with `explicit_bzero()` before calling `munlock()`.

### 4. Changing Page Permissions with `mprotect()`

`mprotect(addr, len, prot)` dynamically changes memory protection flags (`PROT_NONE`, `PROT_READ`, `PROT_WRITE`, `PROT_EXEC`) on page-aligned regions (`sysconf(_SC_PAGESIZE)`):

- **Guard pages:** Map a `PROT_NONE` page adjacent to a stack or buffer so overflows trigger an immediate `SIGSEGV` instead of silent corruption.
- **JIT compilers:** Write machine code into a `PROT_READ | PROT_WRITE` page, then flip it to `PROT_READ | PROT_EXEC` (enforcing W^X — Write XOR Execute).

### 5. Zero-Copy Transfers with `sendfile()`

A naive file-to-socket loop reads bytes into user space and writes them back to kernel space (4 context switches, 2 extra memory copies). Linux's **`sendfile(out_fd, in_fd, &offset, count)`** (`<sys/sendfile.h>`) transfers bytes directly from the page cache to the socket buffer inside the kernel:

```c
#include <sys/sendfile.h>
#include <sys/stat.h>

ssize_t stream_file_to_socket(int sock_fd, int file_fd) {
    struct stat st;
    if (fstat(file_fd, &st) == -1) return -1;

    off_t offset = 0;
    size_t remaining = (size_t)st.st_size;
    while (remaining > 0) {
        ssize_t sent = sendfile(sock_fd, file_fd, &offset, remaining);
        if (sent <= 0) return -1;
        remaining -= (size_t)sent;
    }
    return (ssize_t)st.st_size;
}
```

### 6. System Telemetry with `sysinfo()`

`sysinfo(&info)` (`<sys/sysinfo.h>`) retrieves uptime, 1/5/15-minute load averages, total/free RAM, swap usage, and process count in a single fast syscall without parsing `/proc`:

```c
#include <stdio.h>
#include <sys/sysinfo.h>

int main(void) {
    struct sysinfo si;
    if (sysinfo(&si) == -1) {
        perror("sysinfo");
        return 1;
    }
    unsigned long mb = 1024UL * 1024UL;
    printf("Uptime: %ld s | Procs: %u | RAM: %lu / %lu MiB free\n",
           si.uptime, si.procs,
           (si.freeram * si.mem_unit) / mb,
           (si.totalram * si.mem_unit) / mb);
    return 0;
}
```

## Interpret `read()` by its return value

`read(fd, buffer, count)` requests up to `count` bytes; a successful call may return fewer bytes, and zero means end of file. Pipes, terminals, sockets, and non-blocking descriptors have different readiness and partial-read behavior, so callers should loop until they have the data required by their protocol or have reached EOF. Treat `EINTR`, `EAGAIN`, and invalid descriptors as distinct conditions rather than assuming one call fills the buffer. `strace` can show the actual requested and returned counts when an application appears to hang or truncate data. The [read system call walkthrough](https://freedium-mirror.cfd/blogs.learningdevops.com/deep-dive-understanding-the-read-system-call-from-file-descriptors-to-data-flow-ed090d42c613) demonstrates the common cases.
