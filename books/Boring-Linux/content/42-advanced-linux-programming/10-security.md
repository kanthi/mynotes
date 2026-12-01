---
title: 'Chapter 10: Security'
---

# Chapter 10: Security

Writing secure GNU/Linux software means treating **every input, environment variable, path, and filesystem state as untrusted**, running with the minimum privileges required, and eliminating classic C memory and race-condition vulnerabilities.

## Process Credentials: Real, Effective, and Saved UIDs

Every Linux process tracks three User IDs (and three matching Group IDs):

| Credential | Function | Role |
|------------|----------|------|
| **Real UID (`ruid`)** | `getuid()` | The user who actually launched the process |
| **Effective UID (`euid`)** | `geteuid()` | The UID the kernel checks for file and syscall permissions |
| **Saved Set-UID (`suid`)** | `getresuid()` | Preserves the privileged UID so a `setuid` binary can temporarily drop and re-acquire privilege |

### Dropping Root Privileges Permanently

When a network daemon starts as `root` solely to bind a privileged port (like port 80), drop privileges permanently immediately after `bind()`—**always drop GIDs before UIDs**, because once `euid` is no longer `0`, `setgid()` will fail!

```c
#include <grp.h>
#include <stdio.h>
#include <unistd.h>

int drop_privileges(uid_t target_uid, gid_t target_gid) {
    // 1. Clear supplementary groups (requires root)
    if (setgroups(0, NULL) == -1) return -1;
    // 2. Drop real, effective, and saved GID permanently
    if (setresgid(target_gid, target_gid, target_gid) == -1) return -1;
    // 3. Drop real, effective, and saved UID permanently
    if (setresuid(target_uid, target_uid, target_uid) == -1) return -1;
    // 4. Verify privilege cannot be re-acquired
    if (setuid(0) != -1) return -1;
    return 0;
}
```

> [!TIP]
> On modern Linux, avoid `setuid root` binaries altogether when possible: grant fine-grained **Linux capabilities** instead (such as `CAP_NET_BIND_SERVICE` via `setcap` or systemd's `AmbientCapabilities=CAP_NET_BIND_SERVICE`).

## Classic Linux C Vulnerabilities and Their Fixes

| Vulnerability | Unsafe Pattern | Safe Linux / C Replacement |
|---------------|----------------|----------------------------|
| **Buffer overflow** | `gets()`, `strcpy()`, `sprintf()` | `fgets()`, `snprintf()`, explicit length checks, `-D_FORTIFY_SOURCE=3` |
| **Format string attack** | `printf(user_input);` | `printf("%s", user_input);` (`-Wformat-security`) |
| **Command injection** | `system("df " + user_arg)` | `fork()` + `execve()` with explicit `argv[]` (never invokes `/bin/sh`) |
| **TOCTOU filesystem race** | `access(path)` then `open(path)` | Open first with `openat(..., O_NOFOLLOW)`, then check `fstat(fd)` |
| **Path traversal** | `snprintf(p, n, "%s/%s", dir, req)` | Strict allowlist validation (reject `/`, `..`, NUL) or `openat2(RESOLVE_BENEATH)` |
| **Temp-file symlink race** | `fopen("/tmp/app.tmp", "w")` | `mkstemp()` (mode `0600`, `O_CREAT \| O_EXCL`) |
| **Integer overflow in alloc** | `malloc(count * sizeof(T))` | `calloc(count, sizeof(T))` or `__builtin_mul_overflow()` |

## Compiler Hardening Flags for Production Builds

Enable modern ELF hardening flags in every production `Makefile`:

```makefile
HARDEN_CFLAGS  := -fstack-protector-strong -D_FORTIFY_SOURCE=3 -fPIE -Wformat -Wformat-security
HARDEN_LDFLAGS := -pie -Wl,-z,relro,-z,now,-z,noexecstack
```

- **`-fstack-protector-strong`**: Inserts stack canaries to detect stack buffer overflows before returning.
- **`-fPIE -pie`**: Enables Address Space Layout Randomization (ASLR) for the executable itself.
- **`-Wl,-z,relro,-z,now`**: Full RELRO makes the Global Offset Table (GOT) read-only after startup.
- **`-Wl,-z,noexecstack`**: Marks the stack non-executable (NX).
