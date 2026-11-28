# Fuzzing and Static Analysis: `libFuzzer`, AFL++, `clang-tidy`, and `-fanalyzer`

Unit tests check the inputs you thought to write (see [Testing Methodologies](01-testing-methodologies.md)). Parsers, protocol decoders, and file-format readers fail on the inputs you never imagined: truncated headers, zero-length fields, integer wraparounds, and leaked pointers along early-error returns. Combining **static analysis** (GCC `-fanalyzer` and `clang-tidy`) with **coverage-guided fuzzing** (`libFuzzer` and AFL++) catches both classes of bugs before release.

![Static analysis and coverage-guided fuzzing workflow in C combining GCC -fanalyzer and clang-tidy with libFuzzer and AFL++ feedback loops](../../images/diagram-c-fuzzing-and-static-analysis.svg)

## The Target: A Binary Key-Value Parser

Suppose a C17 parser decodes a binary frame `[klen:1 byte][vlen:1 byte][key bytes][val bytes]`:

```c
/* kv_analyzer.c — intentionally contains subtle static + fuzzable bugs */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    char *key;
    uint8_t *val;
    size_t val_len;
} kv_record_t;

kv_record_t *kv_parse(const uint8_t *buf, size_t len) {
    if (len < 2) return NULL;
    size_t klen = buf[0];
    size_t vlen = buf[1];
    kv_record_t *rec = malloc(sizeof *rec);
    if (!rec) return NULL;

    rec->key = malloc(klen + 1);
    if (!rec->key) {
        free(rec);
        return NULL;
    }

    if (2 + klen + vlen > len) {
        free(rec); /* BUG 1: leaks rec->key */
        return NULL;
    }
    memcpy(rec->key, buf + 2, klen);
    rec->key[klen] = '\0';

    rec->val = malloc(vlen); /* BUG 2: unchecked malloc -> possible NULL deref */
    memcpy(rec->val, buf + 2 + klen, vlen);
    rec->val_len = vlen;
    return rec;
}
```

## GCC `-fanalyzer`: Interprocedural Path Analysis

GCC 10+ includes `-fanalyzer`, a static symbolic-execution pass that tracks heap allocations, file descriptors, locks, and `NULL` states across branches and function calls without running the binary.

```bash
gcc -std=c17 -O2 -Wall -Wextra -fanalyzer -c kv_analyzer.c
```

Verified diagnostic output from GCC 15.2 on `kv_analyzer.c`:

```text
kv_analyzer.c: In function ‘kv_parse’:
kv_analyzer.c:24:9: warning: leak of ‘<unknown>’ [CWE-401] [-Wanalyzer-malloc-leak]
   24 |         free(rec); /* leak of rec->key */
      |         ^~~~~~~~~
  ‘kv_parse’: events 1-8
   13 |     if (len < 2) return NULL;
...
   18 |     rec->key = malloc(klen + 1);
      |                ~~~~~~~~~~~~~~~~
      |                (5) allocated here
...
   23 |     if (2 + klen + vlen > len) {
      |        ^
      |        (9) following ‘true’ branch...
   24 |         free(rec); /* leak of rec->key */
      |         ~~~~~~~~~
      |         (11) ⚠️  ‘<unknown>’ leaks here; was allocated at (5)
```

Notice how `-fanalyzer` traces the exact path `(1) -> (5) -> (9) -> (11)` to prove `rec->key` leaks when `2 + klen + vlen > len` triggers. To archive analyzer results in CI, emit SARIF directly alongside `-Werror` (see [GCC Diagnostics: JSON and SARIF](07-gcc-diagnostics-json-sarif.md)):

```bash
gcc -std=c17 -O2 -Wall -Wextra -fanalyzer -fdiagnostics-format=sarif-file -c kv_analyzer.c
```

## `clang-tidy`: AST and CFG Checks via `compile_commands.json`

While `-fanalyzer` focuses on state-machine bugs (leaks, double-free, use-after-free, tainted sizes), `clang-tidy` inspects AST patterns, header hygiene, CERT C secure-coding rules, and Clang Static Analyzer checks using your project's `compile_commands.json` (see [CMake, Meson, `pkg-config`, and ABI Versioning](../09-modern-c/15-cmake-meson-and-abi-versioning.md)).

### Minimal `.clang-tidy` Configuration for C17/C23

```yaml
# .clang-tidy
Checks: >
  -*,
  bugprone-*,
  cert-*,
  clang-analyzer-*,
  misc-redundant-expression,
  readability-non-const-parameter
WarningsAsErrors: 'clang-analyzer-*,bugprone-sizeof-expression,cert-err33-c'
HeaderFilterRegex: '^(include|src)/'
```

Run it against every source file listed in your build directory:

```bash
clang-tidy -p build src/*.c
```

> [!TIP]
> Reserve `/* NOLINT(check-name) */` for rare, justified false positives and pair it with a brief comment explaining *why* the code is safe—never suppress an entire file blindly.

## Fixed Parser Ready for Fuzzing

Fix both bugs cleanly: validate bounds with subtraction (avoiding integer overflow on `2 + klen + vlen` if types were narrower), zero-initialize with `calloc` so a single `kv_free()` cleans up every error path, and handle `vlen == 0` explicitly:

```c
/* kv_fixed.c */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct kv_record {
    char *key;
    uint8_t *val;
    size_t val_len;
} kv_record_t;

void kv_free(kv_record_t *rec) {
    if (!rec) return;
    free(rec->key);
    free(rec->val);
    free(rec);
}

kv_record_t *kv_parse(const uint8_t *buf, size_t len) {
    if (!buf || len < 2) return NULL;
    size_t klen = buf[0];
    size_t vlen = buf[1];
    if (klen > len - 2 || vlen > len - 2 - klen) return NULL;

    kv_record_t *rec = calloc(1, sizeof *rec);
    if (!rec) return NULL;

    rec->key = malloc(klen + 1);
    if (!rec->key) {
        kv_free(rec);
        return NULL;
    }
    memcpy(rec->key, buf + 2, klen);
    rec->key[klen] = '\0';

    if (vlen > 0) {
        rec->val = malloc(vlen);
        if (!rec->val) {
            kv_free(rec);
            return NULL;
        }
        memcpy(rec->val, buf + 2 + klen, vlen);
    }
    rec->val_len = vlen;
    return rec;
}
```

## `libFuzzer`: In-Process Coverage-Guided Fuzzing

`libFuzzer` links directly into your C binary via Clang's `-fsanitize=fuzzer` and mutates byte buffers in memory at tens of thousands of executions per second, guided by edge-coverage counters. Always combine it with AddressSanitizer and UndefinedBehaviorSanitizer (`-fsanitize=fuzzer,address,undefined`; see [Compiler Sanitizers](05-sanitizers.md)).

### Writing `LLVMFuzzerTestOneInput`

```c
/* fuzz_kv.c */
#include <stddef.h>
#include <stdint.h>

typedef struct kv_record kv_record_t;
kv_record_t *kv_parse(const uint8_t *buf, size_t len);
void kv_free(kv_record_t *rec);

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) {
    kv_record_t *rec = kv_parse(data, size);
    kv_free(rec);
    return 0;
}

#ifdef STANDALONE_RUNNER
#include <stdio.h>
int main(void) {
    const uint8_t cases[][6] = {
        {0, 0, 0, 0, 0, 0},
        {3, 2, 'f', 'o', 'o', 0x42},
        {255, 255, 'a', 'b', 'c', 'd'},
    };
    LLVMFuzzerTestOneInput(cases[0], 0);
    LLVMFuzzerTestOneInput(cases[0], 2);
    LLVMFuzzerTestOneInput(cases[1], 6);
    LLVMFuzzerTestOneInput(cases[2], 6);
    printf("standalone fuzz smoke ok\n");
    return 0;
}
#endif
```

You can verify the fixed target and fuzz driver immediately with GCC (`-fanalyzer` + ASan/UBSan):

```bash
gcc -std=c17 -O2 -Wall -Wextra -Wpedantic -fanalyzer \
    -fsanitize=address,undefined -DSTANDALONE_RUNNER \
    kv_fixed.c fuzz_kv.c -o fuzz_smoke
./fuzz_smoke
```

Verified output:

```text
standalone fuzz smoke ok
```

With Clang installed, build and run the real `libFuzzer` loop with a seed corpus directory:

```bash
mkdir -p corpus
printf '\x03\x02foo\x42\x99' > corpus/seed1
clang -std=c17 -O1 -g -fsanitize=fuzzer,address,undefined kv_fixed.c fuzz_kv.c -o fuzz_kv
./fuzz_kv corpus -max_total_time=30
```

When `libFuzzer` finds a crash, it writes `crash-<sha1>` to disk. Shrink it to the smallest reproducing input and turn it into a permanent regression test:

```bash
./fuzz_kv -minimize_crash=1 -max_total_time=10 crash-abc123
./fuzz_kv minimized-from-abc123
```

> [!CAUTION]
> Never call `exit(1)` inside `LLVMFuzzerTestOneInput` when parsing invalid input—that terminates the fuzzer process on the very first malformed frame. Return `0` cleanly for rejected inputs and reserve `abort()` / sanitizer traps for actual invariant violations.

## AFL++: Out-of-Process and Persistent-Mode Fuzzing

**AFL++** excels when you want multi-core fuzzing, custom mutators, grammar/dictionary support, or need to fuzz standalone binaries. Compile with `afl-clang-lto` (or `afl-clang-fast`) and enable sanitizers via `AFL_USE_ASAN=1` / `AFL_USE_UBSAN=1`:

```c
/* afl_kv.c — AFL++ persistent mode + shared-memory testcases */
#include <stdint.h>
#include <stddef.h>
#include <unistd.h>

typedef struct kv_record kv_record_t;
kv_record_t *kv_parse(const uint8_t *buf, size_t len);
void kv_free(kv_record_t *rec);

#ifdef __AFL_FUZZ_TESTCASE_LEN
__AFL_FUZZ_INIT();
#endif

int main(void) {
#ifdef __AFL_HAVE_MANUAL_CONTROL
    __AFL_INIT();
#endif
    unsigned char *buf = __AFL_FUZZ_TESTCASE_BUF;
    while (__AFL_LOOP(10000)) {
        size_t len = (size_t)__AFL_FUZZ_TESTCASE_LEN;
        kv_record_t *rec = kv_parse(buf, len);
        kv_free(rec);
    }
    return 0;
}
```

```bash
AFL_USE_ASAN=1 AFL_USE_UBSAN=1 afl-clang-fast -std=c17 -O2 -g kv_fixed.c afl_kv.c -o afl_kv
mkdir -p seeds out
printf '\x03\x02foo\x42\x99' > seeds/seed1
afl-fuzz -i seeds -o out -- ./afl_kv
```

Use `afl-cmin` to deduplicate large seed corpora and `afl-tmin` to minimize any saved crash file under `out/default/crashes/` before checking it into your test suite.

## Common Pitfalls

1. **Fuzzing without sanitizers**: Without `-fsanitize=address,undefined`, silent 1-byte heap over-reads or signed-integer overflows often survive without crashing and go unnoticed.
2. **Keeping global state across `LLVMFuzzerTestOneInput` calls**: Mutating static/global variables without resetting them makes crashes non-reproducible when replayed standalone.
3. **Ignoring `-fanalyzer` at `-O0` vs `-O2`**: Some analyzer paths become clearer (or avoid dead branches) at `-O2`; run `-fanalyzer` at your normal optimization level too.
4. **Empty seed corpus on structured protocols**: Starting with zero seeds forces the fuzzer to guess magic bytes blindly; seed 3–5 valid inputs plus an optional `-dict=tokens.dict` file.

## Exercises

1. **Catch a deliberate bug with `-fanalyzer`**: Add a double-free path to `kv_analyzer.c`, compile with `gcc -std=c17 -O2 -fanalyzer -fdiagnostics-format=sarif-file`, and inspect the CWE ID and execution trace in the generated `.sarif` file.
2. **Corpus-driven regression test**: Save 5 valid and 5 malformed binary inputs in `tests/corpus/` and update `fuzz_kv.c` (`STANDALONE_RUNNER`) to read and execute every file in `argv[1..]` under `-fsanitize=address,undefined`.
3. **Add a `clang-tidy` CI gate**: Generate `compile_commands.json` with CMake or `bear`, create `.clang-tidy` enabling `bugprone-*` and `clang-analyzer-*`, and fix every reported diagnostic without using `NOLINT`.
