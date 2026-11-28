# High-Concurrency Networking: `epoll`, `io_uring`, and Zero-Copy I/O

Traditional `select()` and `poll()` scan every registered file descriptor on every wakeup—an $O(N)$ cost that bottlenecks servers holding tens of thousands of mostly idle connections (see [Advanced Networking](03-advanced-networking.md)). On Linux, high-concurrency C services solve this with two kernel mechanisms—**`epoll`** (readiness notification) and **`io_uring`** (completion rings)—paired with **`sendfile()`** and **`splice()`** to eliminate unnecessary user/kernel memory copies.

![Comparison of Linux epoll readiness-based edge-triggered I/O versus io_uring completion-based submission and completion ring buffers](../../images/diagram-c-epoll-vs-io-uring.svg)

## `epoll`: Readiness-Based Event Loops

`epoll` stores the monitored file descriptor set inside the kernel (red-black tree + ready list) so `epoll_wait()` returns **only** the descriptors that are ready, in $O(\text{ready})$ time rather than $O(N)$.

### Level-Triggered (`EPOLLLT`) vs Edge-Triggered (`EPOLLET`)

| Mode | When `epoll_wait` fires | Read/Write requirement | Best for |
|------|-------------------------|------------------------|----------|
| Level-triggered (default) | As long as socket buffer has unread bytes / send space | Single `read()`/`write()` per event is safe | Simpler state machines |
| Edge-triggered (`EPOLLET`) | **Only** when socket state transitions (e.g. empty -> non-empty) | **Must** loop until `EAGAIN`/`EWOULDBLOCK` | High-throughput reactors, avoiding duplicate wakeups |

> [!WARNING]
> In `EPOLLET` mode, reading only 100 bytes when 200 bytes arrived leaves 100 bytes sitting in the kernel buffer. `epoll_wait()` will **not** wake you up again for those leftover bytes—the connection stalls until new data arrives. Always make sockets `O_NONBLOCK` and drain until `EAGAIN`.

### Complete Runnable `EPOLLET` Echo Loop

This C17 program sets up a non-blocking Unix stream `socketpair`, registers one end with `epoll_create1(EPOLL_CLOEXEC)` using `EPOLLET | EPOLLIN | EPOLLRDHUP`, drains all available bytes in a loop until `EAGAIN`, and echoes them back:

```c
/* epoll_et_demo.c */
#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <unistd.h>

static int drain_echo(int fd) {
    char buf[64];
    for (;;) {
        ssize_t n = read(fd, buf, sizeof buf);
        if (n > 0) {
            ssize_t off = 0;
            while (off < n) {
                ssize_t w = write(fd, buf + off, (size_t)(n - off));
                if (w < 0) {
                    if (errno == EINTR) continue;
                    if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                    return -1;
                }
                off += w;
            }
        } else if (n == 0) {
            return 1; /* peer performed orderly shutdown */
        } else {
            if (errno == EINTR) continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) return 0; /* drained */
            return -1;
        }
    }
}

int main(void) {
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0, sv) < 0) {
        perror("socketpair");
        return 1;
    }

    int ep = epoll_create1(EPOLL_CLOEXEC);
    if (ep < 0) {
        perror("epoll_create1");
        return 1;
    }

    struct epoll_event ev = {
        .events = EPOLLIN | EPOLLET | EPOLLRDHUP,
        .data.fd = sv[0],
    };
    if (epoll_ctl(ep, EPOLL_CTL_ADD, sv[0], &ev) < 0) {
        perror("epoll_ctl");
        return 1;
    }

    const char *msg = "edge-triggered-ping";
    if (write(sv[1], msg, strlen(msg)) < 0) {
        perror("write");
        return 1;
    }

    struct epoll_event ready[4];
    int nfds = epoll_wait(ep, ready, 4, 1000);
    for (int i = 0; i < nfds; i++) {
        if (ready[i].events & EPOLLIN) {
            if (drain_echo(ready[i].data.fd) < 0) {
                perror("drain_echo");
                return 1;
            }
        }
    }

    char out[64] = {0};
    ssize_t got = read(sv[1], out, sizeof out - 1);
    printf("epoll_nfds=%d echoed=%zd (%s)\n", nfds, got, out);

    close(ep);
    close(sv[0]);
    close(sv[1]);
    return 0;
}
```

```bash
gcc -std=c17 -O2 -Wall -Wextra -Wpedantic epoll_et_demo.c -o epoll_et_demo
./epoll_et_demo
```

Verified output:

```text
epoll_nfds=1 echoed=19 (edge-triggered-ping)
```

### Multi-Threaded `epoll` and `EPOLLONESHOT`

If multiple worker threads share one `epoll` fd, two threads can wake up on consecutive events for the same socket and race on its state. Adding `EPOLLONESHOT` causes the kernel to disable the fd automatically after one event fires; the owning worker re-arms it with `epoll_ctl(..., EPOLL_CTL_MOD, ...)` only after finishing its state-machine transition. Also prefer `accept4(listen_fd, ..., SOCK_NONBLOCK | SOCK_CLOEXEC)` so newly accepted sockets are non-blocking and close-on-exec atomically without extra `fcntl()` syscalls (see [FD Hygiene and `CLOEXEC`](../15-advanced/07-fd-hygiene-cloexec.md)).

## `io_uring`: Completion-Based Ring Buffers

`epoll` tells you *when* a descriptor is ready, after which you still pay for `read()` / `write()` system calls—and `epoll` cannot notify asynchronously for buffered regular-file disk I/O. Introduced in Linux 5.1, **`io_uring`** shares two lock-free ring buffers between userspace and the kernel via `mmap()`:

1. **Submission Queue (SQ)**: userspace writes **SQEs** (`struct io_uring_sqe`) describing operations (`accept`, `recv`, `send`, `readv`, `writev`).
2. **Completion Queue (CQ)**: the kernel executes those operations asynchronously and appends **CQEs** (`struct io_uring_cqe`) containing the result (`cqe->res`) and caller tag (`cqe->user_data`).

One `io_uring_submit_and_wait()` call can submit dozens of network requests and reap dozens of completions in a single kernel transition (or zero transitions under `IORING_SETUP_SQPOLL`).

### `liburing` TCP Echo Server Skeleton

Install `liburing-dev` (Debian/Ubuntu) or `liburing-devel` (Fedora) and link with `-luring`:

```c
/* uring_echo.c — requires Linux 5.1+ and liburing (-luring) */
#include <liburing.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

enum op_kind { OP_ACCEPT, OP_RECV, OP_SEND };

typedef struct conn {
    enum op_kind kind;
    int fd;
    size_t len;
    char buf[1024];
} conn_t;

static void queue_accept(struct io_uring *ring, int listen_fd) {
    struct io_uring_sqe *sqe = io_uring_get_sqe(ring);
    conn_t *c = calloc(1, sizeof *c);
    c->kind = OP_ACCEPT;
    c->fd = listen_fd;
    io_uring_prep_accept(sqe, listen_fd, NULL, NULL, SOCK_CLOEXEC);
    io_uring_sqe_set_data(sqe, c);
}

static void queue_recv(struct io_uring *ring, conn_t *c) {
    struct io_uring_sqe *sqe = io_uring_get_sqe(ring);
    c->kind = OP_RECV;
    io_uring_prep_recv(sqe, c->fd, c->buf, sizeof c->buf, 0);
    io_uring_sqe_set_data(sqe, c);
}

static void queue_send(struct io_uring *ring, conn_t *c, size_t n) {
    struct io_uring_sqe *sqe = io_uring_get_sqe(ring);
    c->kind = OP_SEND;
    c->len = n;
    io_uring_prep_send(sqe, c->fd, c->buf, n, 0);
    io_uring_sqe_set_data(sqe, c);
}

int main(void) {
    int lfd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    int opt = 1;
    setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof opt);

    struct sockaddr_in addr = {
        .sin_family = AF_INET,
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
        .sin_port = htons(9090),
    };
    if (bind(lfd, (struct sockaddr *)&addr, sizeof addr) < 0 || listen(lfd, 128) < 0) {
        perror("bind/listen");
        return 1;
    }

    struct io_uring ring;
    if (io_uring_queue_init(256, &ring, 0) < 0) {
        perror("io_uring_queue_init");
        return 1;
    }

    queue_accept(&ring, lfd);
    for (;;) {
        io_uring_submit_and_wait(&ring, 1);

        struct io_uring_cqe *cqe;
        unsigned head;
        unsigned count = 0;
        io_uring_for_each_cqe(&ring, head, cqe) {
            conn_t *c = io_uring_cqe_get_data(cqe);
            int res = cqe->res;
            if (c->kind == OP_ACCEPT) {
                if (res >= 0) {
                    conn_t *cli = calloc(1, sizeof *cli);
                    cli->fd = res;
                    queue_recv(&ring, cli);
                }
                free(c);
                queue_accept(&ring, lfd);
            } else if (c->kind == OP_RECV) {
                if (res <= 0) {
                    close(c->fd);
                    free(c);
                } else {
                    queue_send(&ring, c, (size_t)res);
                }
            } else if (c->kind == OP_SEND) {
                if (res <= 0) {
                    close(c->fd);
                    free(c);
                } else {
                    queue_recv(&ring, c);
                }
            }
            count++;
        }
        io_uring_cq_advance(&ring, count);
    }
    io_uring_queue_exit(&ring);
    close(lfd);
    return 0;
}
```

```bash
gcc -std=c17 -O2 -Wall -Wextra uring_echo.c -luring -o uring_echo
```

> [!CAUTION]
> **Buffer lifetime rule in `io_uring`**: Unlike `epoll`, the kernel accesses `c->buf` *after* `io_uring_submit()` returns. Never point an SQE at a stack buffer that goes out of scope or `free()` `conn_t` before its CQE arrives. On newer Linux kernels (5.19+), `io_uring_prep_multishot_accept()` and provided buffer rings (`IORING_REGISTER_PBUF_RING`) avoid re-arming accept SQEs and pre-allocating per-connection buffers.

## Zero-Copy Transfers: `sendfile()` and `splice()`

When serving static files or proxying streams, a naive `read()` + `write()` loop copies every byte from page cache to user memory and straight back into the socket send buffer. Linux offers two syscalls that keep data in kernel space:

- **`sendfile(out_fd, in_fd, &offset, count)`**: streams bytes directly from a seekable file (`in_fd`) to a socket (`out_fd`)—network cards supporting scatter-gather DMA can transmit directly from kernel page cache.
- **`splice(fd_in, off_in, fd_out, off_out, len, flags)`**: moves kernel page references between any file descriptor and a Linux **pipe** (`pipe2()`), enabling zero-copy socket-to-socket proxies (`socket -> pipe -> socket`).

```c
/* sendfile_demo.c */
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/sendfile.h>
#include <sys/socket.h>
#include <unistd.h>

int main(void) {
    int memfd = memfd_create("payload", MFD_CLOEXEC);
    int sv[2];
    if (memfd < 0 || socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sv) < 0) {
        perror("setup");
        return 1;
    }

    const char *payload = "zero-copy-sendfile-payload";
    size_t len = strlen(payload);
    if (write(memfd, payload, len) != (ssize_t)len) {
        perror("write");
        return 1;
    }

    off_t off = 0;
    ssize_t sent = sendfile(sv[0], memfd, &off, len);

    char recvbuf[64] = {0};
    ssize_t got = read(sv[1], recvbuf, sizeof recvbuf - 1);
    printf("sendfile_sent=%zd off=%lld received=%zd (%s)\n",
           sent, (long long)off, got, recvbuf);

    close(memfd);
    close(sv[0]);
    close(sv[1]);
    return 0;
}
```

Verified output:

```text
sendfile_sent=26 off=26 received=26 (zero-copy-sendfile-payload)
```

For small HTTP headers followed by a `sendfile()` body, set `TCP_CORK` (or pass `MSG_MORE` on the header `send()`) so the kernel coalesces the header and first file chunk into a single TCP segment instead of sending a tiny packet first.

## Common Pitfalls

1. **Starvation in `EPOLLET` loops**: Draining one very busy client forever in `while (1)` starves other ready sockets; cap bytes per turn and re-schedule if needed, or drain until `EAGAIN` with bounded per-fd work.
2. **Ignoring partial `send()` / `sendfile()` returns**: Non-blocking sockets may transfer fewer bytes than requested; always track `offset` and `remaining` in the connection struct.
3. **Freeing `io_uring` buffers on timeout without `IORING_OP_ASYNC_CANCEL`**: If you cancel or time out a connection, wait for the cancellation CQE before freeing the buffer the kernel might still touch.
4. **Assuming `io_uring` works inside every container sandbox**: Some restricted container runtimes (`seccomp` profiles) block `io_uring_setup` (`EPERM`/`ENOSYS`); keep an `epoll` fallback path when targeting arbitrary deployments.

## Exercises

1. **Multi-client `EPOLLET` server**: Extend `epoll_et_demo.c` to listen on `127.0.0.1:0` with `accept4(..., SOCK_NONBLOCK | SOCK_CLOEXEC)`, handle partial writes with `EPOLLOUT`, and tear down cleanly on `EPOLLRDHUP`.
2. **Pipe-backed `splice()` proxy**: Build a C17 TCP forwarder using `pipe2(pfd, O_NONBLOCK | O_CLOEXEC)` and two `splice(..., SPLICE_F_MOVE | SPLICE_F_NONBLOCK)` calls so proxied bytes never enter userspace.
3. **`io_uring` buffer safety check**: Run your `liburing` echo server under AddressSanitizer (`-fsanitize=address`) while bombarding it with rapid client connects and abrupt disconnects (`RST`), confirming zero use-after-free bugs on `conn_t`.
