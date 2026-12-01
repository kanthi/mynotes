---
title: 'Chapter 11: A Sample GNU/Linux Application'
---

# Chapter 11: A Sample GNU/Linux Application

This capstone ties together Chapters 1–10 by building a complete, modular **HTTP System Monitor** in C. The server accepts HTTP requests over a TCP socket, forks a child process per connection (isolating crashes), dynamically loads a shared-object plugin (`.so`) matching the requested endpoint via `dlopen()`, reads live kernel telemetry from `/proc` or `gettimeofday()`, and streams an HTML response back to the client.

![Modular GNU/Linux System Monitor Architecture](../../images/diagram-alp-server-architecture.svg)

## Architecture & Module Contract (`server.h`)

Every plugin shared object (such as `time.so`, `processes.so`, `issue.so`, `diskfree.so`) exports a single C function `void module_generate(int fd)` that writes its HTML body directly to the client socket descriptor:

```c
/* server.h */
#ifndef SERVER_H
#define SERVER_H

#include <stdint.h>

typedef void (*module_generate_fn)(int fd);

void server_run(uint16_t port, const char *module_dir);
int  module_dispatch(const char *module_dir, const char *module_name, int client_fd);

#endif
```

## Dynamic Plugin Loader with Path Validation (`module.c`)

To prevent path traversal attacks (such as `GET /../../etc/passwd`), `module_dispatch()` enforces a strict alphanumeric allowlist on the module name before constructing `<module_dir>/<name>.so`:

```c
/* module.c */
#include "server.h"
#include <ctype.h>
#include <dlfcn.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

static int is_safe_module_name(const char *name) {
    if (!name || name[0] == '\0' || strlen(name) > 32) return 0;
    for (const char *p = name; *p; p++) {
        if (!isalnum((unsigned char)*p) && *p != '_' && *p != '-') return 0;
    }
    return 1;
}

int module_dispatch(const char *module_dir, const char *module_name, int client_fd) {
    if (!is_safe_module_name(module_name)) return -1;

    char so_path[PATH_MAX];
    snprintf(so_path, sizeof(so_path), "%s/%s.so", module_dir, module_name);

    void *handle = dlopen(so_path, RTLD_NOW);
    if (!handle) return -1;

    module_generate_fn gen = (module_generate_fn)dlsym(handle, "module_generate");
    if (!gen) {
        dlclose(handle);
        return -1;
    }

    gen(client_fd);
    dlclose(handle);
    return 0;
}
```

## Forking HTTP Server Core (`server.c`)

The master server sets `SO_REUSEADDR`, installs a `SIGCHLD` reaper so forked workers never turn into zombies, and parses the HTTP request line (`GET /<module> HTTP/1.1`):

```c
/* server.c */
#include "server.h"
#include <errno.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

static void reap_children(int sig) {
    (void)sig;
    int saved = errno;
    while (waitpid(-1, NULL, WNOHANG) > 0) {}
    errno = saved;
}

static void handle_client(int client_fd, const char *module_dir) {
    char req[1024];
    ssize_t n = read(client_fd, req, sizeof(req) - 1);
    if (n <= 0) return;
    req[n] = '\0';

    char method[16], path[128];
    if (sscanf(req, "%15s %127s", method, path) != 2 || strcmp(method, "GET") != 0) {
        const char *bad = "HTTP/1.0 400 Bad Request\r\nContent-Type: text/plain\r\n\r\nBad Request\n";
        (void)write(client_fd, bad, strlen(bad));
        return;
    }

    const char *mod = (path[0] == '/') ? path + 1 : path;
    const char *ok_hdr = "HTTP/1.0 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n\r\n";
    (void)write(client_fd, ok_hdr, strlen(ok_hdr));

    if (module_dispatch(module_dir, mod, client_fd) != 0) {
        const char *nf = "<h1>404 Module Not Found</h1>\n";
        (void)write(client_fd, nf, strlen(nf));
    }
}

void server_run(uint16_t port, const char *module_dir) {
    struct sigaction sa = { 0 };
    sa.sa_handler = reap_children;
    sa.sa_flags = SA_RESTART | SA_NOCLDSTOP;
    sigaction(SIGCHLD, &sa, NULL);

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    int opt = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr = { 0 };
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(port);

    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) == -1 || listen(srv, 64) == -1) {
        perror("bind/listen");
        exit(EXIT_FAILURE);
    }

    printf("System monitor listening on port %u (modules: %s)\n", port, module_dir);
    for (;;) {
        int client_fd = accept(srv, NULL, NULL);
        if (client_fd == -1) {
            if (errno == EINTR) continue;
            perror("accept");
            break;
        }
        pid_t pid = fork();
        if (pid == 0) {
            close(srv);
            handle_client(client_fd, module_dir);
            close(client_fd);
            _exit(0);
        }
        close(client_fd);
    }
}
```

## Example Plugins: `time.so` and `processes.so`

```c
/* time_mod.c -> compiled as time.so */
#include <stdio.h>
#include <time.h>

void module_generate(int fd) {
    time_t now = time(NULL);
    struct tm tm_utc;
    gmtime_r(&now, &tm_utc);
    char buf[64];
    strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S UTC", &tm_utc);
    dprintf(fd, "<html><body><h1>Server Time</h1><p>%s</p></body></html>\n", buf);
}
```

```c
/* processes_mod.c -> compiled as processes.so */
#include <ctype.h>
#include <dirent.h>
#include <stdio.h>

void module_generate(int fd) {
    DIR *proc = opendir("/proc");
    if (!proc) return;

    dprintf(fd, "<html><body><h1>Running Processes</h1><ul>\n");
    struct dirent *ent;
    while ((ent = readdir(proc)) != NULL) {
        if (!isdigit((unsigned char)ent->d_name[0])) continue;
        char comm_path[64], comm[128] = "?";
        snprintf(comm_path, sizeof(comm_path), "/proc/%s/comm", ent->d_name);
        FILE *fp = fopen(comm_path, "r");
        if (fp) {
            if (fgets(comm, sizeof(comm), fp)) {
                dprintf(fd, "<li>PID %s: %s</li>\n", ent->d_name, comm);
            }
            fclose(fp);
        }
    }
    dprintf(fd, "</ul></body></html>\n");
    closedir(proc);
}
```

## Building and Running with GNU Make

```makefile
CC      := gcc
CFLAGS  := -std=c17 -Wall -Wextra -g -D_POSIX_C_SOURCE=200809L
LDFLAGS := -rdynamic -ldl

all: sysmon time.so processes.so

sysmon: main.c server.c module.c
	$(CC) $(CFLAGS) $^ -o $@ $(LDFLAGS)

time.so: time_mod.c
	$(CC) $(CFLAGS) -fPIC -shared $< -o $@

processes.so: processes_mod.c
	$(CC) $(CFLAGS) -fPIC -shared $< -o $@

clean:
	rm -f sysmon *.so
```

Run `./sysmon --port 8080 --module-dir .` and query `curl http://localhost:8080/time` or `curl http://localhost:8080/processes`.
