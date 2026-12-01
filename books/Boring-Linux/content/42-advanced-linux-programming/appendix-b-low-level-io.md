---
title: 'Appendix B: Low-Level I/O'
---

# Appendix B: Low-Level I/O

While `<stdio.h>` (`fopen`, `fread`, `fprintf`) provides user-space buffering for convenience, systems programs frequently need direct, unbuffered **POSIX file descriptor I/O** (`<fcntl.h>`, `<unistd.h>`) for pipes, sockets, device files, non-blocking event loops, and exact control over kernel syscalls.

## Core File Descriptor Operations

| System Call | Purpose |
|-------------|---------|
| `open(path, flags, mode)` / `openat(dirfd, ...)` | Open or create a file; always pass `O_CLOEXEC` in multithreaded daemons |
| `read(fd, buf, count)` | Read up to `count` bytes; returns `0` on EOF, `-1` on error |
| `write(fd, buf, count)` | Write up to `count` bytes; may write **fewer** than `count` bytes! |
| `lseek(fd, offset, whence)` | Reposition file offset (`SEEK_SET`, `SEEK_CUR`, `SEEK_END`) on seekable files |
| `pread()` / `pwrite()` | Atomic positional read/write without modifying the shared file offset (thread-safe!) |
| `close(fd)` | Release descriptor; check return value on write-opened files for deferred flush errors |

## Handling Short Writes and `EINTR`

On pipes, sockets, and interrupted slow devices, `write()` is allowed to write **fewer bytes than requested** or fail with `EINTR` when a signal arrives. Always wrap low-level writes in a retry loop:

```c
#include <errno.h>
#include <stddef.h>
#include <unistd.h>

ssize_t write_all(int fd, const void *buf, size_t len) {
    const unsigned char *p = (const unsigned char *)buf;
    size_t remaining = len;

    while (remaining > 0) {
        ssize_t n = write(fd, p, remaining);
        if (n == -1) {
            if (errno == EINTR) continue;
            return -1;
        }
        p += (size_t)n;
        remaining -= (size_t)n;
    }
    return (ssize_t)len;
}
```

## Scatter-Gather (Vector) I/O with `readv()` and `writev()`

When sending a protocol header and body stored in separate buffers, calling `write()` twice incurs two syscalls (and can trigger Nagle/delayed-ACK stalls on TCP sockets). **`writev()`** (`<sys/uio.h>`) transmits an array of `struct iovec` buffers in a **single atomic syscall** without copying them into an intermediate buffer:

```c
#include <stdio.h>
#include <string.h>
#include <sys/uio.h>
#include <unistd.h>

int main(void) {
    const char *header = "HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\n";
    const char *body   = "Hello from writev()!\n";

    struct iovec iov[2] = {
        { .iov_base = (void *)header, .iov_len = strlen(header) },
        { .iov_base = (void *)body,   .iov_len = strlen(body)   },
    };

    ssize_t written = writev(STDOUT_FILENO, iov, 2);
    if (written == -1) {
        perror("writev");
        return 1;
    }
    return 0;
}
```
