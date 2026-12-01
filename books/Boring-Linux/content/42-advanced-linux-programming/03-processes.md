---
title: 'Chapter 3: Processes'
---

# Chapter 3: Processes

A Linux process is an isolated execution environment with its own virtual address space, file descriptor table, credentials, and process ID (**PID**). Understanding how UNIX separates process creation (`fork`) from program loading (`execve`), how signals deliver asynchronous events, and how `waitpid` reaps terminated children is foundational to every Linux daemon and shell.

![Linux Process Lifecycle](../../images/diagram-alp-process-lifecycle.svg)

## Inspecting Processes

Every process has a unique `pid_t` returned by `getpid()` and a parent PID returned by `getppid()`. From the shell, `ps -ef`, `ps auxf`, and `pstree -p` display the live process hierarchy rooted at PID 1 (`systemd`).

## Creating Processes: `fork()` and `exec*()`

Unlike `CreateProcess()` on Windows, POSIX splits process creation into two orthogonal primitives:

1. **`fork()`** duplicates the calling process. Thanks to **Copy-on-Write (CoW)** page tables, the kernel does not copy physical RAM until either parent or child writes to a shared page.
   - Returns **`0`** in the child process.
   - Returns the **child's PID (`> 0`)** in the parent process.
   - Returns **`-1`** on error (e.g., `EAGAIN` when hitting `RLIMIT_NPROC` or cgroup `pids.max`).
2. **`execve()`** (and wrappers `execl`, `execlp`, `execv`, `execvp`) replaces the calling process's address space with a new executable image **without changing its PID**. Open file descriptors survive across `exec` unless marked `FD_CLOEXEC` (`O_CLOEXEC`).

### Complete Runnable Example: `spawn()` Helper with `fork` + `execvp` + `waitpid`

```c
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static pid_t spawn(const char *program, char *const arg_list[]) {
    fflush(stdout);
    fflush(stderr);

    pid_t child_pid = fork();
    if (child_pid == -1) {
        perror("fork");
        return -1;
    }
    if (child_pid == 0) {
        execvp(program, arg_list);
        // Only reached if execvp() fails! Always use _exit(), never exit(),
        // so the child does not flush parent stdio buffers or run atexit() hooks.
        perror("execvp");
        _exit(127);
    }
    return child_pid;
}

int main(void) {
    char *args[] = { "ls", "-l", "/", NULL };
    pid_t pid = spawn("ls", args);
    if (pid == -1) return EXIT_FAILURE;

    int status = 0;
    while (waitpid(pid, &status, 0) == -1) {
        if (errno == EINTR) continue; // Retry if interrupted by a signal
        perror("waitpid");
        return EXIT_FAILURE;
    }

    if (WIFEXITED(status)) {
        printf("Child %d exited normally with code %d\n", pid, WEXITSTATUS(status));
    } else if (WIFSIGNALED(status)) {
        printf("Child %d killed by signal %d\n", pid, WTERMSIG(status));
    }
    return EXIT_SUCCESS;
}
```

## Handling Signals Safely with `sigaction()`

Avoid the legacy `signal()` function—its reset behavior varies across UNIX systems. Always use **`sigaction()`** (`<signal.h>`).

### Async-Signal-Safety Rules

A signal handler can interrupt your program between *any two machine instructions*—even in the middle of `malloc()` or `printf()`. Therefore:

- **Only call async-signal-safe functions** inside a handler (e.g., `write()`, `_exit()`, `waitpid()`). Never call `printf()`, `malloc()`, or `pthread_mutex_lock()`.
- Set a **`volatile sig_atomic_t`** flag in the handler and handle the event cleanly in your main loop (or use Linux's `signalfd()` to receive signals as normal readable bytes in `epoll`/`poll`).

```c
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static volatile sig_atomic_t stop_requested = 0;

static void handle_sigterm(int sig) {
    (void)sig;
    stop_requested = 1;
}

int main(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = handle_sigterm;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = SA_RESTART;

    if (sigaction(SIGINT, &sa, NULL) == -1 || sigaction(SIGTERM, &sa, NULL) == -1) {
        perror("sigaction");
        return 1;
    }

    printf("PID %d running. Send SIGINT or SIGTERM to stop.\n", getpid());
    while (!stop_requested) {
        pause();
    }
    printf("Shutting down cleanly.\n");
    return 0;
}
```

## Process Termination, Zombies, and `SIGCHLD`

When a child terminates, the kernel frees its memory and open files immediately, but retains a tiny entry in the process table (its PID, exit status, and CPU usage) so the parent can retrieve it. Until reaped via `waitpid()`, that child is a **zombie (`Z`)**.

To reap asynchronous children without blocking the main loop, install a `SIGCHLD` handler that loops with `WNOHANG` (because multiple `SIGCHLD` signals arriving simultaneously can coalesce into a single delivery):

```c
static void reap_children(int sig) {
    (void)sig;
    int saved_errno = errno;
    while (waitpid(-1, NULL, WNOHANG) > 0) {
        // Reap every exited child currently pending
    }
    errno = saved_errno;
}
```
