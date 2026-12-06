# Build system and tests

Zig's build system describes targets, options, dependencies, and generated artifacts in code. A project should make its supported platforms and toolchain assumptions easy to discover.

## Keep the build graph small

Declare dependencies and build steps explicitly. Avoid downloading mutable dependencies during a normal build. Pin external packages and use the lock file where the selected compiler release supports it. Separate unit tests from integration tests that require network or system privileges.

The build API changes between Zig releases, so choose a compiler version and use the matching documentation. A tutorial or copied `build.zig` from another release can fail even when the source code is sound.

## Test behavior and boundaries

Test parsing, allocation failure, and integer boundary cases. For a TCP service, test malformed frames and client disconnects. For a compiler exercise, test both valid programs and syntax or type errors. Keep tests deterministic and avoid depending on timing without a synchronization strategy.

Run formatting, tests, and cross-compilation checks in CI. Record target triples and required system libraries so users can reproduce the build on a clean machine.
