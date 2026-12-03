---
title: Automate Bisect with Tests
---

# Automate Bisect with Tests

Manual `git bisect` breaks down when a build takes 30 seconds or the search spans 15 steps. `git bisect run` delegates the entire loop to an executable script or command, running unattended until it prints the first bad commit.

## The Exit Code Contract

`git bisect run <cmd> [args...]` executes `<cmd>` at each midpoint and interprets its process exit code strictly:

| Exit Code | Meaning to Git | Action Taken |
| :--- | :--- | :--- |
| `0` | `good` (or `--term-old`? No: `0` always means `old`/`good`) | Marks commit as `good` (or `term-old`) |
| `1`..`124`, `126`, `127` | `bad` (or `term-new`) | Marks commit as `bad` (or `term-new`) |
| `125` | `skip` | Commit cannot be tested; Git picks another candidate |
| `128`..`255` | Fatal abort | Stops `git bisect run` immediately (for example, `SIGKILL` = 137) |

> [!WARNING]
> Shell exit code `127` ("command not found") and `126` ("permission denied") fall into the `1..127` range, so Git treats a missing test script or typo as `bad` rather than aborting! Always test your script once on a known `good` and known `bad` commit before launching `git bisect run`.

When using custom terms via `--term-old` and `--term-new`, exit code `0` maps to `--term-old` and `1..127` (excluding `125`) maps to `--term-new`.

## Writing a Deterministic Bisect Script

A production-grade bisect script must be self-contained, hermetic, and careful about build failures versus test failures. If a build fails, returning `1` falsely marks the commit as `bad` (introducing the runtime bug). A build failure must return `125` so Git skips the commit.

```bash
#!/usr/bin/env bash
set -uo pipefail

# Ensure stale build artifacts from the previous step do not leak
rm -rf ./dist

# Build step: exit 125 if compilation fails so bisect skips this commit
if ! go build -o ./dist/app ./cmd/app; then
  exit 125
fi

# Test step: run only the targeted regression test with a hard timeout
timeout 15s go test -count=1 -run '^TestTokenExpiryJitter$' ./internal/auth
rc=$?

if [[ $rc -eq 124 ]]; then
  # Timeout exceeded; treat hang as a regression (bad)
  exit 1
fi

exit "$rc"
```

Note two critical details in this script:
1. `set -e` is omitted intentionally so `go build` and `timeout` exit codes can be inspected explicitly rather than terminating the script with an arbitrary code.
2. `-count=1` disables Go's test cache, preventing cached results from a prior commit from poisoning the current midpoint.

Make the script executable and store it **outside** the tracked repository (for example `/tmp/bisect-test.sh`), or keep it untracked and excluded from `git clean`. If the script is tracked in Git, checking out older commits will delete or revert your script mid-bisect.

```bash
chmod +x /tmp/bisect-test.sh
git bisect start HEAD v2.14.0
git bisect run /tmp/bisect-test.sh
```

## Handling Flaky Tests and Nondeterminism

If a bug reproduces only 30% of the time (for example, a race condition or timing-sensitive deadlock), a single test run will misclassify `bad` commits as `good` 70% of the time. One false `good` corrupts the entire binary search because Git discards everything older than that commit.

To bisect a flaky bug reliably, repeat the test $K$ times inside the wrapper script:

```bash
#!/usr/bin/env bash
set -uo pipefail

go build -race -o /tmp/bisect-bin ./cmd/worker || exit 125

# Run up to 10 iterations; fail immediately on the first reproduction
for i in $(seq 1 10); do
  if ! /tmp/bisect-bin --self-test; then
    echo "Reproduced failure on attempt $i"
    exit 1
  fi
done

exit 0
```

If the failure probability per run is $p = 0.30$, running $K = 10$ iterations reduces the false-negative probability to $(1 - 0.30)^{10} \approx 0.028$. For concurrency bugs in Go, adding `-race` or `-cpu=1,4` often increases $p$ close to $1.0$, shrinking both $K$ and total runtime.

## Environment Hygiene Across Checkouts

Checking out commits across months of history changes dependencies, generated files, and lockfiles. Common pitfalls include:

- **Untracked generated files blocking checkout**: If a test generates `coverage.out` or `build/`, an older commit might have a tracked file at the same path, causing `git checkout` to abort. Clean generated directories at the start and end of your script, or build into `/tmp`.
- **Submodules out of sync**: If the repository uses submodules, run `git submodule update --init --recursive` at the top of the bisect script (exiting `125` on failure).
- **Dependency drift**: In Node, Python, or Rust projects, run `npm ci` / `uv sync --frozen` / `cargo fetch` only when the lockfile hash changes, caching dependencies by lockfile checksum in `/tmp` to avoid minutes of redundant installs per step.

```bash
#!/usr/bin/env bash
set -uo pipefail

lock_hash=$(sha256sum package-lock.json | cut -d' ' -f1)
cache_dir="/tmp/bisect-nm-$lock_hash"

if [[ ! -d "$cache_dir" ]]; then
  rm -rf node_modules
  npm ci --ignore-scripts || exit 125
  cp -a node_modules "$cache_dir"
else
  rm -rf node_modules
  cp -a "$cache_dir" node_modules
fi

npx vitest run tests/auth/session.spec.ts
```

## Inverting Exit Codes for Fixed-Behavior Searches

When using `git bisect run` to find a commit that *fixed* a bug, remember that `git bisect run` still expects exit `0` for `--term-old` and non-zero (`1..124`) for `--term-new`. Invert the test's exit code in your wrapper:

```bash
#!/usr/bin/env bash
# Searching for the commit that FIXED a failing test:
# old (broken) must exit 0; new (fixed) must exit 1.
if pytest -q tests/test_parser.py; then
  exit 1   # Fixed -> term-new
else
  exit 0   # Still broken -> term-old
fi
```

> [!TIP]
> Always capture the output of an unattended run with `git bisect run /tmp/bisect-test.sh | tee /tmp/bisect-run.log` so you can audit every step's classification if the result looks unexpected.

Related chapters: [Binary Searching Bugs with Git Bisect](01-binary-search-bugs.md), [2 AM Production Debugging](03-production-debugging.md), and [Hands-On: git bisect](04-hands-on-bisect.md).
