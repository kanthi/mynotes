---
title: 'Chapter 7: The /proc File System'
---

# Chapter 7: The `/proc` File System

`/proc` is a **virtual kernel filesystem** (`procfs`) mounted at boot. Its files occupy zero bytes on disk: whenever a program reads a file under `/proc`, the Linux kernel dynamically generates the text or symlink target directly from live kernel data structures. Tools like `ps`, `top`, `free`, `uptime`, and `lsof` are simply user-space parsers over `/proc`.

## System-Wide `/proc` Entries

| Path | Information Exposed |
|------|---------------------|
| `/proc/cpuinfo` | CPU architecture, cores, flags, cache sizes, frequency |
| `/proc/meminfo` | Detailed physical RAM, page cache, slab, and swap counters |
| `/proc/uptime` | Seconds since boot and cumulative idle CPU seconds |
| `/proc/loadavg` | 1-, 5-, and 15-minute load averages and runnable/total tasks |
| `/proc/mounts` | Currently mounted filesystems (symlink to `/proc/self/mounts`) |
| `/proc/version` | Running Linux kernel version, compiler, and build timestamp |
| `/proc/sys/*` | Tunable kernel parameters (read/write via `sysctl`) |

## Per-Process `/proc/<pid>/` Entries

Every running process has a directory `/proc/<pid>/`, and `/proc/self/` is a magic symlink that always resolves to the **calling process's own PID**:

| Path | Contents |
|------|----------|
| `/proc/<pid>/cmdline` | Full `argv[]` separated by **`\0` (NUL) bytes** (not spaces!) |
| `/proc/<pid>/environ` | Process environment variables separated by `\0` bytes |
| `/proc/<pid>/exe` | Symlink to the exact executable binary on disk |
| `/proc/<pid>/cwd` | Symlink to the process's current working directory |
| `/proc/<pid>/status` | Human-readable UID/GID, memory (`VmRSS`), thread count, signal masks |
| `/proc/<pid>/stat` | Single-line machine-readable scheduler & timing fields (used by `ps`/`top`) |
| `/proc/<pid>/fd/` | Directory of symlinks for every open file descriptor (`0`, `1`, `2`, ...) |
| `/proc/<pid>/maps` | Virtual memory mappings (code, heap, stack, shared libraries) |

## Reading `/proc` Safely from C

Because `/proc` files report `st_size == 0` in `stat()`, **never** allocate a buffer based on `stat().st_size`. Read in a loop until `read()` returns `0` (EOF).

### Complete C Example: Reading Process Executable Path and Command Line

```c
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static void print_self_exe(void) {
    char exe_path[PATH_MAX];
    ssize_t len = readlink("/proc/self/exe", exe_path, sizeof(exe_path) - 1);
    if (len == -1) {
        perror("readlink(/proc/self/exe)");
        return;
    }
    exe_path[len] = '\0';
    printf("Executable: %s\n", exe_path);
}

static void print_cmdline(pid_t pid) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/cmdline", pid);

    FILE *fp = fopen(path, "rb");
    if (!fp) {
        perror("fopen");
        return;
    }

    char buf[4096];
    size_t n = fread(buf, 1, sizeof(buf) - 1, fp);
    fclose(fp);

    printf("PID %d cmdline: ", pid);
    for (size_t i = 0; i < n; i++) {
        putchar(buf[i] == '\0' ? ' ' : buf[i]);
    }
    putchar('\n');
}

int main(void) {
    print_self_exe();
    print_cmdline(getpid());
    return EXIT_SUCCESS;
}
```

### Handling TOCTOU Races When Scanning `/proc`

Processes start and exit constantly while you iterate over `/proc` with `opendir("/proc")`. If `fopen("/proc/<pid>/stat")` returns `ENOENT` or `ESRCH`, treat it as a normal race (the process exited mid-scan) rather than a fatal error.

## Use procfs as a live diagnostic interface

`/proc` is a virtual filesystem that exposes process state and selected kernel counters; it does not hold ordinary persistent files. A process directory such as `/proc/<pid>` can reveal status, command-line arguments, open file descriptors, mappings, and limits. System-wide files such as `meminfo`, `loadavg`, and `interrupts` provide a view into current kernel state. Read these values as interfaces with documented meaning, not as a stable place to store application data. The [procfs field guide](https://freedium-mirror.cfd/medium.com/@bektiaw/proc-the-linux-kernel-interface-every-engineer-should-know-e8673fe8ff69) surveys common paths and their use in troubleshooting.
