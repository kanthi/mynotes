---
title: 'Chapter 5: Interprocess Communication (IPC)'
---

# Chapter 5: Interprocess Communication (IPC)

Because Linux processes have isolated virtual address spaces, they cannot directly read each other's variables. **Interprocess Communication (IPC)** provides kernel-mediated channels and shared memory mappings so cooperating processes can exchange data and synchronize safely.

![Linux IPC Mechanisms](../../images/diagram-alp-ipc-mechanisms.svg)

## Choosing an IPC Mechanism

| Mechanism | Scope | Data Copy Cost | Built-in Sync? | Best Fit |
|-----------|-------|----------------|----------------|----------|
| Anonymous `pipe()` | Parent / child | 2 copies (user -> kernel -> user) | Yes (blocking + EOF) | Shell pipelines, parent-child stdout capture |
| Named FIFO (`mkfifo`) | Unrelated local processes | 2 copies | Yes | Simple unidirectional local streams |
| Shared memory (`shm_open` + `mmap`) | Local processes | **0 copies** (shared RAM pages) | **No** (add semaphores/atomics) | High-throughput ring buffers, shared state |
| File-backed `mmap(MAP_SHARED)` | Local processes + disk persistence | Page-cache backed | **No** (`msync` + `fcntl`/sem) | Memory-mapped databases, shared caches |
| `AF_UNIX` socket | Local processes | 2 copies | Yes (full-duplex) | Local daemons, passing FDs (`SCM_RIGHTS`) |
| `AF_INET` / `AF_INET6` socket | Local or network | Kernel TCP/IP stack | Yes (full-duplex) | Network services, HTTP/RPC servers |

## 1. Pipes and FIFOs

A `pipe(int fds[2])` returns two file descriptors: `fds[0]` for reading and `fds[1]` for writing. Always close the unused ends immediately after `fork()`—otherwise the reader will **never see EOF** because a live write descriptor still exists!

```c
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    int fds[2];
    if (pipe(fds) == -1) {
        perror("pipe");
        return EXIT_FAILURE;
    }

    pid_t pid = fork();
    if (pid == 0) {
        close(fds[1]); // Child only reads
        char buf[128];
        ssize_t n = read(fds[0], buf, sizeof(buf) - 1);
        if (n > 0) {
            buf[n] = '\0';
            printf("Child received: %s", buf);
        }
        close(fds[0]);
        _exit(0);
    }

    close(fds[0]); // Parent only writes
    const char *msg = "hello over anonymous pipe\n";
    write(fds[1], msg, strlen(msg));
    close(fds[1]); // Signals EOF to child
    waitpid(pid, NULL, 0);
    return EXIT_SUCCESS;
}
```

## 2. POSIX Shared Memory (`shm_open` + `mmap`) and Semaphores

Shared memory is the fastest IPC on Linux because both processes map the exact same physical pages into their address spaces. Pair POSIX shared memory (`<sys/mman.h>`, `<fcntl.h>`) with a POSIX named semaphore (`sem_open`) or a process-shared semaphore (`sem_init(&s, 1, 1)`) stored inside the shared segment:

```c
#include <fcntl.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define SHM_NAME "/alp_demo_shm"
#define SEM_NAME "/alp_demo_sem"

typedef struct {
    int counter;
    char message[64];
} SharedState;

int main(void) {
    int fd = shm_open(SHM_NAME, O_CREAT | O_RDWR, 0600);
    if (fd == -1) { perror("shm_open"); return EXIT_FAILURE; }

    if (ftruncate(fd, sizeof(SharedState)) == -1) {
        perror("ftruncate");
        return EXIT_FAILURE;
    }

    SharedState *state = mmap(NULL, sizeof(SharedState),
                              PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (state == MAP_FAILED) { perror("mmap"); return EXIT_FAILURE; }

    sem_t *sem = sem_open(SEM_NAME, O_CREAT, 0600, 1);
    sem_wait(sem);
    state->counter += 1;
    snprintf(state->message, sizeof(state->message), "updated count=%d", state->counter);
    printf("Shared state: %s\n", state->message);
    sem_post(sem);

    sem_close(sem);
    munmap(state, sizeof(SharedState));
    // Call shm_unlink(SHM_NAME) and sem_unlink(SEM_NAME) when tearing down permanently.
    return EXIT_SUCCESS;
}
```

Compile with `-lrt -pthread` (on older glibc; modern glibc 2.34+ merges `librt` and `libpthread` into `libc`).

## 3. UNIX Domain Sockets (`AF_UNIX`) and TCP Sockets (`AF_INET`)

Sockets provide full-duplex bidirectional communication using the exact same `socket()` -> `bind()` -> `listen()` -> `accept()` / `connect()` state machine for both local UNIX sockets and network TCP sockets:

- **`AF_UNIX` (`struct sockaddr_un`):** Uses a filesystem path (e.g., `/run/app/control.sock`). Faster than TCP loopback, supports filesystem permission enforcement (`chmod 0660`), peer credential inspection (`SO_PEERCRED`), and passing open file descriptors between unrelated processes (`SCM_RIGHTS`).
- **`AF_INET` / `AF_INET6`:** Always set `SO_REUSEADDR` before `bind()` so restarting a server does not fail with `EADDRINUSE` while old connections sit in `TIME_WAIT`, and convert ports/addresses using `htons()` / `inet_pton()`.

```c
int listen_tcp(uint16_t port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd == -1) return -1;

    int opt = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr = { 0 };
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(port);

    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == -1 ||
        listen(fd, 128) == -1) {
        close(fd);
        return -1;
    }
    return fd;
}
```
