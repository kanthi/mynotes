---
title: 'Chapter 2: Writing Good GNU/Linux Software'
---

# Chapter 2: Writing Good GNU/Linux Software

Well-behaved GNU/Linux programs follow consistent UNIX conventions: they accept both short (`-o`) and GNU long (`--output`) flags, separate normal output (`stdout`) from diagnostics (`stderr`), return meaningful exit codes, respect environment variables, create temporary files atomically without symlink races, and link cleanly against shared libraries.

## Parsing Command-Line Options with `getopt_long`

Never hand-parse `argv` with fragile `strcmp` loops. GNU glibc provides `getopt_long()` (`<getopt.h>`), which handles bundled short flags (`-vf file`), `--flag=value`, `--flag value`, and `--` to terminate option scanning.

```c
#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>

static void print_usage(FILE *stream, const char *prog, int exit_code) {
    fprintf(stream, "Usage: %s [options] [input...]\n", prog);
    fprintf(stream,
            "  -h, --help             Display this help message.\n"
            "  -o, --output <file>    Write output to <file>.\n"
            "  -v, --verbose          Print verbose diagnostics.\n");
    exit(exit_code);
}

int main(int argc, char *argv[]) {
    const char *output_file = NULL;
    int verbose = 0;

    static const struct option long_opts[] = {
        { "help",    no_argument,       NULL, 'h' },
        { "output",  required_argument, NULL, 'o' },
        { "verbose", no_argument,       NULL, 'v' },
        { NULL,      0,                 NULL,  0  }
    };

    int opt;
    while ((opt = getopt_long(argc, argv, "ho:v", long_opts, NULL)) != -1) {
        switch (opt) {
            case 'h': print_usage(stdout, argv[0], EXIT_SUCCESS); break;
            case 'o': output_file = optarg; break;
            case 'v': verbose = 1; break;
            case '?': print_usage(stderr, argv[0], EXIT_FAILURE); break;
            default:  abort();
        }
    }

    if (verbose) {
        fprintf(stderr, "output=%s\n", output_file ? output_file : "(stdout)");
    }
    for (int i = optind; i < argc; i++) {
        printf("positional arg: %s\n", argv[i]);
    }
    return EXIT_SUCCESS;
}
```

## Standard I/O Streams and Buffering

Every Linux process starts with three open file descriptors wrapped in `<stdio.h>` streams:

| Stream | FD | Default Buffering | Purpose |
|--------|----|-------------------|---------|
| `stdin` | `0` | Line-buffered (TTY) / block-buffered (pipe) | Program input |
| `stdout` | `1` | Line-buffered (TTY) / block-buffered (pipe/file) | Structured program output |
| `stderr` | `2` | **Unbuffered** | Errors, warnings, and progress messages |

> [!TIP]
> When `stdout` is redirected to a file or pipe, it switches from line-buffered to block-buffered (typically 4 KiB). Call `fflush(stdout)` before `fork()` so buffered output is not duplicated by both parent and child!

## Exit Codes and Error Reporting

- Return `0` (`EXIT_SUCCESS`) on success and a non-zero value (`1`–`125`, or `EXIT_FAILURE`) on failure. Exit codes `128 + N` are conventionally reserved by shells to report termination by signal `N`.
- Always check return values of system calls and format errors with `perror("context")` or `strerror(errno)` (or thread-safe `strerror_r`).
- Remember `errno` is **thread-local** in glibc, and is only meaningful immediately after a failing call (a successful call does not reset `errno` to `0`).

## Environment Variables

Access environment variables via `getenv("NAME")` (`<stdlib.h>`) or inspect the entire `extern char **environ;` array. Never trust environment variables blindly in privileged programs (for example, `TMPDIR` or `LD_PRELOAD`), and prefer `secure_getenv()` in setuid/privileged code.

```c
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    const char *server = getenv("APP_SERVER");
    if (!server || server[0] == '\0') {
        server = "localhost";
    }
    printf("Connecting to %s\n", server);
    return EXIT_SUCCESS;
}
```

## Creating Secure Temporary Files with `mkstemp`

Never use `tmpnam()`, `tempnam()`, or predictable filenames under `/tmp`—they are vulnerable to **TOCTOU symlink attacks** where an attacker pre-creates a symlink at the predicted path.

Always use **`mkstemp()`**, which atomically creates the file with `O_CREAT | O_EXCL` and mode `0600`, and immediately `unlink()` it if no other process needs to open it by path:

```c
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int create_anonymous_temp_file(void) {
    char tmpl[] = "/tmp/app-work-XXXXXX";
    int fd = mkstemp(tmpl);
    if (fd == -1) {
        perror("mkstemp");
        return -1;
    }
    // Unlink immediately: the inode stays alive until `fd` is closed,
    // guaranteeing automatic cleanup even if the process crashes!
    unlink(tmpl);
    return fd;
}
```

## Static vs. Shared Libraries and Dynamic Loading (`dlopen`)

- **Static archive (`.a`):** Built with `ar rcs libutil.a util.o`. Copied into the final executable at link time.
- **Shared object (`.so`):** Compiled with `-fPIC` and linked with `-shared`:

```bash
gcc -fPIC -Wall -Wextra -c plugin.c -o plugin.o
gcc -shared -o libplugin.so plugin.o
```

- **Runtime plugin loading (`dlopen` / `dlsym` / `dlclose`):** Link the host binary with `-ldl` (built into glibc 2.34+) and `-rdynamic` (so plugins can resolve host symbols). Chapter 11 uses `dlopen()` to load modular system-monitor plugins on demand.
