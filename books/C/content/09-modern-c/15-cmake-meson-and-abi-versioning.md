# CMake, Meson, `pkg-config`, and Shared Library ABI Versioning

Modern C projects rarely compile with a single `gcc main.c` command once they split across multiple translation units, third-party dependencies, and shared libraries. A reliable build setup answers three questions automatically: how to compile with consistent flags, how to hand exact compiler commands to static analyzers and language servers (`compile_commands.json`), and how to ship a shared library (`.so`) whose binary interface (`SONAME` and exported symbol versions) remains stable across releases.

![Shared library ABI boundary showing -fvisibility=hidden, MYLIB_API, linker version scripts, and SONAME symlinks](../../images/diagram-c-abi-symbol-visibility.svg)

## The Library We Will Build (`libring`)

To keep every build file and linker flag concrete, consider a small C17 ring-buffer library split into a public header, a private implementation, and a consumer program:

```text
ringbuf/
├── include/
│   └── ring.h          # Public API + RING_API visibility macro
├── src/
│   ├── ring.c          # Implementation (opaque struct ring_buf)
│   └── ring.map        # Linker version script (RING_1.0, RING_1.1)
├── examples/
│   └── demo.c          # Consumer binary
├── CMakeLists.txt      # CMake build + SOVERSION + pkg-config export
└── meson.build         # Meson build + gnu_symbol_visibility + pkg-config
```

### Public Header with Explicit Symbol Visibility

By default on ELF systems (Linux, BSD), every non-`static` function in a `.c` file is exported into the shared library's dynamic symbol table (`.dynsym`). That exposes internal helpers, bloats symbol tables, slows dynamic linking, and invites callers to depend on private functions you meant to change later.

The clean pattern is to compile with `-fvisibility=hidden` (see [C17 and C23 Features](03-c17-c23-features.md) and [Modern C Development Practices](04-modern-practices.md)) and annotate only the public API with `RING_API`:

```c
/* include/ring.h */
#ifndef RING_H
#define RING_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#if defined(_WIN32)
  #ifdef RING_BUILDING_DLL
    #define RING_API __declspec(dllexport)
  #else
    #define RING_API __declspec(dllimport)
  #endif
#elif defined(__GNUC__) || defined(__clang__)
  #define RING_API __attribute__((visibility("default")))
#else
  #define RING_API
#endif

typedef struct ring_buf ring_buf_t; /* opaque handle hides struct layout */

RING_API ring_buf_t *ring_new(size_t capacity);
RING_API void ring_free(ring_buf_t *rb);
RING_API bool ring_push(ring_buf_t *rb, uint64_t val);
RING_API bool ring_pop(ring_buf_t *rb, uint64_t *out);
RING_API bool ring_peek(const ring_buf_t *rb, uint64_t *out);
RING_API const char *ring_version(void);

#endif
```

Keeping `struct ring_buf` opaque (declared only in `ring.c`) is the single strongest ABI guarantee in C: you can add fields or change internal representation without breaking compiled callers (see [Opaque Handles and Bindable Library APIs](../07-structures/06-opaque-handles-and-bindable-library-apis.md)).

### Implementation and Consumer

```c
/* src/ring.c */
#define RING_BUILDING_DLL
#include "ring.h"
#include <stdlib.h>

struct ring_buf {
    size_t cap, head, tail, len;
    uint64_t *data;
};

/* Omitted from .dynsym because of -fvisibility=hidden */
static size_t next_idx(size_t idx, size_t cap) {
    return (idx + 1U) % cap;
}

ring_buf_t *ring_new(size_t capacity) {
    if (capacity == 0) return NULL;
    ring_buf_t *rb = malloc(sizeof *rb);
    if (!rb) return NULL;
    rb->data = calloc(capacity, sizeof *rb->data);
    if (!rb->data) {
        free(rb);
        return NULL;
    }
    rb->cap = capacity;
    rb->head = rb->tail = rb->len = 0;
    return rb;
}

void ring_free(ring_buf_t *rb) {
    if (!rb) return;
    free(rb->data);
    free(rb);
}

bool ring_push(ring_buf_t *rb, uint64_t val) {
    if (!rb || rb->len == rb->cap) return false;
    rb->data[rb->tail] = val;
    rb->tail = next_idx(rb->tail, rb->cap);
    rb->len++;
    return true;
}

bool ring_pop(ring_buf_t *rb, uint64_t *out) {
    if (!rb || !out || rb->len == 0) return false;
    *out = rb->data[rb->head];
    rb->head = next_idx(rb->head, rb->cap);
    rb->len--;
    return true;
}

bool ring_peek(const ring_buf_t *rb, uint64_t *out) {
    if (!rb || !out || rb->len == 0) return false;
    *out = rb->data[rb->head];
    return true;
}

const char *ring_version(void) { return "1.2.0"; }
```

```c
/* examples/demo.c */
#include "ring.h"
#include <stdio.h>

int main(void) {
    ring_buf_t *rb = ring_new(4);
    ring_push(rb, 10);
    ring_push(rb, 20);

    uint64_t top = 0, val = 0;
    ring_peek(rb, &top);
    ring_pop(rb, &val);
    printf("version=%s peek=%llu popped=%llu\n",
           ring_version(), (unsigned long long)top, (unsigned long long)val);

    ring_free(rb);
    return 0;
}
```

## Shared Library ABI Versioning: `SONAME` and Symbol Maps

When a binary links dynamically against `-lring`, the linker records the library's `DT_SONAME` inside the executable's ELF dynamic section—not the bare filename `libring.so` and not the full patch version `libring.so.1.2.0`.

| File / Link | Role | When it changes |
|-------------|------|-----------------|
| `libring.so.1.2.0` | Real shared object binary | Every release (patch/minor/major) |
| `libring.so.1` | Symlink matching `DT_SONAME` (`ldconfig`) | Only when ABI breaks (`1` -> `2`) |
| `libring.so` | Development symlink used by `-lring` | Points to current `SONAME` |

### Linker Version Scripts (`ring.map`)

Compiler visibility hides private functions, while an ELF linker version script (`--version-script`) tags every exported symbol with the release version that introduced it and acts as a hard allowlist (`local: *;`):

```text
/* src/ring.map */
RING_1.0 {
  global:
    ring_new;
    ring_free;
    ring_push;
    ring_pop;
    ring_version;
  local:
    *;
};

RING_1.1 {
  global:
    ring_peek;
} RING_1.0;
```

Building and inspecting this directly with `gcc` demonstrates how the pieces lock together:

```bash
gcc -std=c17 -O2 -Wall -Wextra -Wpedantic -fPIC -fvisibility=hidden -c src/ring.c -o ring.o
gcc -shared -Wl,-soname,libring.so.1 -Wl,--version-script=src/ring.map ring.o -o libring.so.1.2.0
ln -sf libring.so.1.2.0 libring.so.1
ln -sf libring.so.1 libring.so

gcc -std=c17 -O2 -Wall -Wextra -Wpedantic examples/demo.c -Iinclude -L. -Wl,-rpath,'$ORIGIN' -lring -o demo
./demo
readelf -d libring.so.1.2.0 | grep SONAME
nm -D --defined-only libring.so.1.2.0
```

Verified output with GCC 15.2:

```text
version=1.2.0 peek=10 popped=10
 0x000000000000000e (SONAME)             Library soname: [libring.so.1]
0000000000000000 A RING_1.0
0000000000000000 A RING_1.1
00000000000008a0 T ring_free@@RING_1.0
0000000000000820 T ring_new@@RING_1.0
0000000000000980 T ring_peek@@RING_1.1
0000000000000920 T ring_pop@@RING_1.0
00000000000008cc T ring_push@@RING_1.0
00000000000009c0 T ring_version@@RING_1.0
```

> [!IMPORTANT]
> If a binary only calls `ring_new` and `ring_pop` (both in `RING_1.0`), its ELF metadata records dependency on `RING_1.0`, allowing package managers like `rpm` and `dpkg` to infer exact minimum library versions automatically.

## CMake: Target-Based Builds and `SOVERSION`

Modern CMake treats every library and executable as a **target** with scoped properties (`PUBLIC`, `PRIVATE`, `INTERFACE`) rather than global `include_directories()` or `CMAKE_C_FLAGS` mutations.

```cmake
# CMakeLists.txt
cmake_minimum_required(VERSION 3.20)
project(ringbuf VERSION 1.2.0 LANGUAGES C)

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include(GNUInstallDirs)

add_library(ring SHARED src/ring.c)
add_library(ring::ring ALIAS ring)

target_include_directories(ring
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
        $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>
)

set_target_properties(ring PROPERTIES
    VERSION ${PROJECT_VERSION}
    SOVERSION ${PROJECT_VERSION_MAJOR}
    C_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN YES
)

target_compile_options(ring PRIVATE
    -Wall -Wextra -Wpedantic
)

if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    target_link_options(ring PRIVATE
        "-Wl,--version-script=${CMAKE_CURRENT_SOURCE_DIR}/src/ring.map"
    )
    set_property(TARGET ring APPEND PROPERTY LINK_DEPENDS
        "${CMAKE_CURRENT_SOURCE_DIR}/src/ring.map"
    )
endif()

add_executable(ring_demo examples/demo.c)
target_link_libraries(ring_demo PRIVATE ring::ring)

configure_file(ring.pc.in "${CMAKE_CURRENT_BINARY_DIR}/ring.pc" @ONLY)

install(TARGETS ring
    LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}
    ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR}
)
install(FILES include/ring.h DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/ring.pc"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/pkgconfig"
)
```

For C23 builds, switch `CMAKE_C_STANDARD` to `23` (supported in CMake 3.21+ with GCC 14+/Clang 18+). Always configure **out-of-source**:

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build --parallel
./build/ring_demo
```

## Meson: Concise Defaults and Built-in `pkg-config`

Meson prioritizes fast Ninja generation, strict out-of-source builds by design, automatic `compile_commands.json`, and first-class `pkg-config` generation:

```meson
# meson.build
project('ringbuf', 'c',
  version : '1.2.0',
  default_options : [
    'c_std=c17',
    'warning_level=3',
    'b_ndebug=if-release',
  ]
)

inc = include_directories('include')
vscript = files('src/ring.map')
link_args = []
if host_machine.system() == 'linux'
  link_args += '-Wl,--version-script=' + meson.current_source_dir() / 'src/ring.map'
endif

libring = shared_library('ring',
  'src/ring.c',
  include_directories : inc,
  version : meson.project_version(),
  soversion : '1',
  gnu_symbol_visibility : 'hidden',
  link_args : link_args,
  link_depends : vscript,
  install : true,
)

install_headers('include/ring.h')

pkg = import('pkgconfig')
pkg.generate(libring,
  description : 'Opaque C17 ring buffer library',
)

executable('ring_demo',
  'examples/demo.c',
  include_directories : inc,
  link_with : libring,
)
```

```bash
meson setup builddir --buildtype=debugoptimized
meson compile -C builddir
./builddir/ring_demo
```

## `pkg-config` and `compile_commands.json`

### How `pkg-config` Works

Consumers should never hardcode `-I/usr/local/include` or `-lring` when a library ships a `.pc` metadata file (`ring.pc.in` for CMake, or auto-generated by Meson):

```ini
# ring.pc.in
prefix=@CMAKE_INSTALL_PREFIX@
libdir=${prefix}/@CMAKE_INSTALL_LIBDIR@
includedir=${prefix}/@CMAKE_INSTALL_INCLUDEDIR@

Name: ring
Description: Opaque C17 ring buffer library
Version: @PROJECT_VERSION@
Libs: -L${libdir} -lring
Cflags: -I${includedir}
```

Once installed (or pointed to via `PKG_CONFIG_PATH`), consumers query flags portably:

```bash
PKG_CONFIG_PATH=/tmp/stage/lib/pkgconfig pkg-config --cflags --libs ring
# Example: -I/tmp/stage/include -L/tmp/stage/lib -lring
```

### `compile_commands.json`

Both CMake (`-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`) and Meson (always enabled in `builddir/`) emit a JSON compilation database recording the exact compiler invocation for every `.c` file:

```json
[
  {
    "directory": "/path/to/ringbuf/build",
    "command": "/usr/bin/gcc -Dring_EXPORTS -I../include -O2 -g -std=c17 -fPIC -fvisibility=hidden -Wall -Wextra -Wpedantic -o CMakeFiles/ring.dir/src/ring.c.o -c ../src/ring.c",
    "file": "../src/ring.c"
  }
]
```

Language servers (`clangd`), linters (`clang-tidy`), and cross-reference tools read this file automatically (often symlinked into the repo root as `ln -s build/compile_commands.json .`) so diagnostics match your actual build flags instead of guessing headers or `-D` macros.

> [!TIP]
> If you build with plain `Makefile`s and still want a compilation database, wrap `make` with `bear -- make` to capture `compile_commands.json` without rewriting the build system.

## Common Pitfalls

1. **Breaking ABI without bumping `SOVERSION`**: Removing a public symbol, changing a struct's size/offsets exposed in a header, or altering an `enum` value breaks already-compiled binaries. Keep structs opaque or bump `SOVERSION`.
2. **Forgetting `LINK_DEPENDS` on version scripts**: Without `LINK_DEPENDS` (CMake) or `link_depends` (Meson), editing `ring.map` will not relink the `.so`.
3. **Hardcoding `-rpath` into installed binaries**: Use `-Wl,-rpath,'$ORIGIN'` only for relocatable local layouts or rely on CMake/Meson's automatic build-tree RPATH stripping during `install`.
4. **Checking `build/` or `compile_commands.json` into Git**: Both contain machine-specific absolute paths; keep them in `.gitignore`.

## Exercises

1. **Add a versioned symbol**: Add `size_t ring_len(const ring_buf_t *rb)` to `ring.h` and `ring.c`, put it under a new `RING_1.2 { global: ring_len; } RING_1.1;` block in `ring.map`, rebuild, and verify with `nm -D libring.so.1.2.0` that `ring_len@@RING_1.2` appears while `next_idx` remains absent.
2. **CMake & Meson parity**: Build `ringbuf` with both CMake and Meson, install each into separate staging prefixes (`/tmp/stage-cmake` and `/tmp/stage-meson`), and compile an external `app.c` using `PKG_CONFIG_PATH=... pkg-config --cflags --libs ring`.
3. **ABI safety check**: Inspect the difference in `nm -D` output when compiling `ring.c` with and without `-fvisibility=hidden` (and without the version script).
4. **C23 upgrade**: Switch `CMAKE_C_STANDARD` / `c_std` to `c23`, mark `ring_new` with `[[nodiscard]]`, and verify your compiler emits a warning if a caller drops the returned pointer.
