---
title: 'Chapter 6: Devices'
---

# Chapter 6: Devices

A defining principle of UNIX and Linux is **"everything is a file."** Hardware devices (NVMe disks, serial ports, sound cards, keyboards) and virtual kernel devices (`/dev/null`, `/dev/urandom`, `/dev/tty`) appear as special entries in `/dev` managed dynamically by **`devtmpfs`** and **`udev`**. User-space programs interact with them through standard `open()`, `read()`, `write()`, `close()`, and device-specific `ioctl()` calls.

## Character Devices vs. Block Devices

Run `ls -l /dev/null /dev/nvme0n1` to see the first character of the mode string and the **major, minor** device numbers:

```text
crw-rw-rw- 1 root root   1, 3 Dec  1 09:00 /dev/null
brw-rw---- 1 root disk 259, 0 Dec  1 09:00 /dev/nvme0n1
```

| Type | Mode Prefix | Transfer Model | Examples |
|------|-------------|----------------|----------|
| **Character device** | `c` | Unbuffered sequential byte stream (typically not seekable) | `/dev/null`, `/dev/zero`, `/dev/urandom`, `/dev/ttyS0`, `/dev/pts/0` |
| **Block device** | `b` | Fixed-size blocks (512 B / 4 KiB), random-access, buffered through kernel page cache | `/dev/sda`, `/dev/nvme0n1`, `/dev/loop0`, `/dev/dm-0` |

- **Major number:** Identifies the kernel driver responsible for the device (inspect `/proc/devices`).
- **Minor number:** Identifies the specific device instance or partition managed by that driver.

## Essential Virtual Devices

| Device | Behavior |
|--------|----------|
| `/dev/null` | Discards all writes; returns immediate EOF (`0` bytes) on read |
| `/dev/zero` | Returns an infinite stream of `0x00` bytes on read |
| `/dev/full` | Writes always fail with `ENOSPC` (useful for testing disk-full error paths!) |
| `/dev/urandom` | Cryptographically secure pseudorandom byte stream (prefer `getrandom()` syscall in new C code) |
| `/dev/loopN` | Loopback block device backed by a regular file (managed with `losetup`) |

## Device Control with `ioctl()`

Standard `read()` and `write()` move data bytes, but hardware and kernel subsystems need out-of-band control operations (querying terminal dimensions, setting serial baud rates, ejecting optical media, configuring KVM virtual CPUs). That is the job of **`ioctl(int fd, unsigned long request, ...)`** (`<sys/ioctl.h>`).

### Complete C Example: Querying Terminal Window Size via `TIOCGWINSZ`

```c
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(void) {
    struct winsize ws;
    if (!isatty(STDOUT_FILENO)) {
        fprintf(stderr, "stdout is not a terminal\n");
        return EXIT_FAILURE;
    }
    if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == -1) {
        perror("ioctl(TIOCGWINSZ)");
        return EXIT_FAILURE;
    }
    printf("Terminal size: %u rows x %u columns (%u x %u px)\n",
           ws.ws_row, ws.ws_col, ws.ws_xpixel, ws.ws_ypixel);
    return EXIT_SUCCESS;
}
```

### Checking Device Type Programmatically

Use `fstat()` and the macros `S_ISCHR(st.st_mode)`, `S_ISBLK(st.st_mode)`, `major(st.st_rdev)`, and `minor(st.st_rdev)` (`<sys/sysmacros.h>`) to verify a file descriptor's device identity before issuing `ioctl()` commands.
