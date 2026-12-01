---
title: 'Appendix C: Table of Signals'
---

# Appendix C: Table of Signals

Linux delivers asynchronous notifications to processes using **signals** (defined in `<signal.h>` and documented in `man 7 signal`). Use `kill -l` to list all signal names and numbers on your host architecture.

## Standard Linux Signals (x86-64 / ARM64)

| Number | Signal | Default Action | Catchable / Ignorable? | Typical Cause |
|--------|--------|----------------|------------------------|---------------|
| `1` | `SIGHUP` | Terminate | Yes | Controlling terminal closed; daemons conventionally reload config |
| `2` | `SIGINT` | Terminate | Yes | Interactive interrupt (`Ctrl+C`) from terminal |
| `3` | `SIGQUIT` | Core dump | Yes | Interactive quit (`Ctrl+\`) from terminal |
| `4` | `SIGILL` | Core dump | Yes | Illegal or malformed CPU instruction |
| `5` | `SIGTRAP` | Core dump | Yes | Debugger breakpoint / trace trap (`int3`) |
| `6` | `SIGABRT` | Core dump | Yes | Process called `abort()` or failed an `assert()` |
| `7` | `SIGBUS` | Core dump | Yes | Bus error (misaligned access or `mmap` beyond truncated file) |
| `8` | `SIGFPE` | Core dump | Yes | Arithmetic exception (e.g., integer divide by zero) |
| `9` | `SIGKILL` | Terminate | **No** | Unconditional immediate termination by kernel |
| `10` | `SIGUSR1` | Terminate | Yes | User-defined application signal 1 |
| `11` | `SIGSEGV` | Core dump | Yes | Invalid virtual memory access (null deref, write to read-only page) |
| `12` | `SIGUSR2` | Terminate | Yes | User-defined application signal 2 |
| `13` | `SIGPIPE` | Terminate | Yes | Write to a pipe or socket with no readers (ignore in network servers!) |
| `14` | `SIGALRM` | Terminate | Yes | Real-time timer expired (`alarm()`, `setitimer()`) |
| `15` | `SIGTERM` | Terminate | Yes | Polite shutdown request (default signal of `kill` and `systemctl stop`) |
| `17` | `SIGCHLD` | Ignore | Yes | Child process stopped, continued, or terminated |
| `18` | `SIGCONT` | Continue | Yes | Resume a stopped process |
| `19` | `SIGSTOP` | Stop | **No** | Unconditional stop (pause execution) |
| `20` | `SIGTSTP` | Stop | Yes | Terminal stop (`Ctrl+Z`) |
| `28` | `SIGWINCH` | Ignore | Yes | Terminal window resized (triggers `TIOCGWINSZ` re-query) |

> [!TIP]
> In every TCP or UNIX socket server, ignore `SIGPIPE` at startup (`signal(SIGPIPE, SIG_IGN)`) or pass `MSG_NOSIGNAL` to `send()`, so a client disconnecting mid-write returns `EPIPE` instead of terminating your server process!
