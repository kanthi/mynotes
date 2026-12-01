---
title: 'Chapter 1: Getting Started'
---

# Chapter 1: Getting Started

Systems programming on GNU/Linux relies on a small, composable core toolchain: a programmer's editor (**Emacs** or Vim), the **GCC** compiler driver, **GNU Make** for incremental builds, and **GDB** for source-level and assembly-level debugging. Mastering these four tools eliminates guesswork before you ever write your first `fork()` or `socket()` call.

## Editing C/C++ Source with Emacs

GNU Emacs remains a staple in Linux systems programming because it integrates directly with GCC (`M-x compile`), GDB (`M-x gdb`), and man pages (`M-x man`) inside a single terminal or GUI session:

| Shortcut | Action |
|----------|--------|
| `C-x C-f` | Open or create a file (`find-file`) |
| `C-x C-s` | Save current buffer |
| `C-x 2` / `C-x 3` | Split window horizontally / vertically |
| `M-x compile` | Run `make -k` and jump to compiler errors with ``C-x ` `` |
| `M-x gdb` | Launch GDB inside an Emacs buffer synced to source lines |
| `M-x man` | Open a Linux manual page (e.g., `2 open`) in a split buffer |

## Compiling with GCC

GCC (`gcc` for C, `g++` for C++) orchestrates four distinct stages: **preprocessing** (`-E`), **compilation to assembly** (`-S`), **assembling to an ELF object file** (`-c`), and **linking** into an executable or shared library.

### Essential GCC Flags for Systems Code

```bash
# Compile a single file with modern C17, strict warnings, and DWARF debug symbols
gcc -std=c17 -Wall -Wextra -Wpedantic -Werror -g -O0 main.c -o app

# Separate compilation (compile to .o, then link)
gcc -std=c17 -Wall -Wextra -g -c main.c -o main.o
gcc -std=c17 -Wall -Wextra -g -c reciprocal.c -o reciprocal.o
gcc main.o reciprocal.o -lm -o reciprocal
```

| Flag | Purpose |
|------|---------|
| `-Wall -Wextra -Wpedantic` | Enables standard, extra, and ISO C conformance warnings |
| `-g` / `-g3` | Embeds DWARF debugging symbols (including macro definitions with `-g3`) |
| `-O0` vs `-O2` | `-O0` for predictable GDB stepping; `-O2` for production builds |
| `-I<dir>` / `-L<dir>` / `-l<lib>` | Header search path, library search path, and library link name (`-lm`, `-lpthread`) |
| `-fsanitize=address,undefined` | Enables AddressSanitizer and UndefinedBehaviorSanitizer during testing |

### Multi-File Example

```c
/* reciprocal.h */
#ifndef RECIPROCAL_H
#define RECIPROCAL_H

double reciprocal(int value);

#endif
```

```c
/* reciprocal.c */
#include <assert.h>
#include "reciprocal.h"

double reciprocal(int value) {
    assert(value != 0);
    return 1.0 / (double)value;
}
```

```c
/* main.c */
#include <stdio.h>
#include <stdlib.h>
#include "reciprocal.h"

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <nonzero-int>\n", argv[0]);
        return EXIT_FAILURE;
    }
    int n = atoi(argv[1]);
    printf("The reciprocal of %d is %g\n", n, reciprocal(n));
    return EXIT_SUCCESS;
}
```

## Automating Builds with GNU Make

**GNU Make** rebuilds only the object files whose source or header dependencies have changed since the last build. Remember that recipe lines **must** be indented with a literal Tab character (`\t`), never spaces.

```makefile
CC      := gcc
CFLAGS  := -std=c17 -Wall -Wextra -Wpedantic -g -MMD -MP
LDFLAGS :=
LDLIBS  := -lm

TARGET  := reciprocal
SRCS    := main.c reciprocal.c
OBJS    := $(SRCS:.c=.o)
DEPS    := $(OBJS:.o=.d)

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(OBJS)
	$(CC) $(LDFLAGS) $^ -o $@ $(LDLIBS)

%.o: %.c
	$(CC) $(CFLAGS) -c $< -o $@

-include $(DEPS)

clean:
	rm -f $(TARGET) $(OBJS) $(DEPS)
```

Using `-MMD -MP` with `-include $(DEPS)` instructs GCC to emit `.d` header dependency files automatically so editing `reciprocal.h` triggers recompilation of every `.c` file that includes it.

## Debugging with GDB

Always compile with `-g -O0` when debugging so local variables are not optimized out into registers.

```bash
gdb --args ./reciprocal 5
```

Inside GDB:

```text
(gdb) break reciprocal        # Set breakpoint on function entry
(gdb) run                     # Start program with args ("5")
(gdb) list                    # Show surrounding source lines
(gdb) print value             # Inspect variable value
(gdb) next                    # Step over function call
(gdb) step                    # Step into function call
(gdb) backtrace               # Print full call stack
(gdb) watch value             # Hardware watchpoint: break when `value` changes
(gdb) continue                # Resume until next breakpoint or exit
(gdb) quit
```

### Debugging Core Dumps

When a program crashes with `SIGSEGV` outside GDB, enable core dumps and inspect the crash post-mortem:

```bash
ulimit -c unlimited
./reciprocal 0                # Triggers SIGABRT from assert(value != 0)
gdb ./reciprocal core         # Or `coredumpctl gdb` on systemd hosts
```
