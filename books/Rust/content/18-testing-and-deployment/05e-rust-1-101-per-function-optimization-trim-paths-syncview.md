# Rust 1.101: Per-Function Optimization, trim-paths and SyncView

Rust 1.101.0, released 24 December 2026, is a build-control release: it lets you tune optimization per function instead of per crate, strip machine-specific paths out of build outputs, choose default Cargo profiles, and share interior-mutable state across threads without a lock in one specific, compiler-proven pattern. None of it changes how everyday Rust is written, but each piece removes a workaround that production and reproducible-build setups have carried for years.

Upgrade the usual way:

```bash
rustup update stable
```

## Per-function optimization with `#[optimize(...)]`

Until now, optimization strategy was a profile-level choice: a crate was built for size or for speed, and a single hot (or cold) function could not opt out. Rust 1.101 stabilizes an attribute with three forms:

```rust
#[optimize(size)]
fn rarely_called() {
    // Optimized to minimise code size even in a speed-tuned build.
}

#[optimize(speed)]
fn hot_loop() {
    // Optimized for speed even in a size-tuned build.
}

#[optimize(none)]
fn debug_me() {
    // Most optimizations skipped, easing debugging of this
    // function without slowing the rest of the program.
}
```

Two caveats from the release notes matter in practice:

- The attribute only affects optimized builds. At `-C opt-level=0` it has no effect, so it will not change debug-build behaviour or compile times there.
- These are hints, not guarantees. A `speed` function can occasionally end up smaller than the same function marked `size`; measure with your usual benchmarking (see [Benchmarking with Criterion](02-benchmarking-with-criterion.md)) before and after, rather than assuming the label is the outcome.

Typical uses: `size` for error-formatting and cold paths in size-constrained binaries, `speed` for the one parser or codec loop inside an otherwise size-tuned embedded or CLI build, and `none` for a function you need to step through in a release build.

## Cargo `trim-paths`: reproducible, private build outputs

Absolute paths from the build machine — your username, home directory, CI workspace layout — have long leaked into Rust build artifacts, hurting both privacy and reproducibility. After nearly a decade of requests, Cargo's `trim-paths` profile setting (RFC 3127) is stable in 1.101:

```toml
[profile.release]
trim-paths = "object"
```

Opt in per profile as above; the Rust team is considering making `"object"` the default for some built-in profiles in a future release. If a debugger, profiler, crash reporter or coverage tool misbehaves with trimmed paths, the release notes ask for a report on the tracking issue — check your symbolication pipeline before rolling this out to shipped binaries, since path trimming is exactly the kind of change that only breaks when someone reads a backtrace.

## Default Cargo profiles: `build.profile` and `install.profile`

Cargo gains two configuration settings to choose the default profile for most build commands and for `cargo install` respectively. The immediate motivation is forward-looking: the team is exploring making the `dev` profile faster to build, for example by generating less debuginfo by default. If you rely on a debugger, pin the old behaviour now in `.cargo/config.toml`:

```toml
[build]
profile = "debug"
```

That keeps full debugger support regardless of how `dev` evolves in future releases.

## Cargo fetches git dependencies with the `git` CLI

When fetching git dependencies, Cargo now uses the installed `git` CLI by default and falls back to its built-in git support only when `git` is absent. Fetches therefore respect your SSH configuration and authentication setup — the common source of "works in my shell, fails in Cargo" for private git dependencies. Cargo plans to require `git` for git fetches in a future release; if the new default breaks your environment, `net.git-fetch-with-cli=false` switches back temporarily, and the team asks for a bug report. CI images that deliberately omit `git` should note the direction of travel.

## `SyncView`: sharing without `Sync`, proven at compile time

`SyncView` (in `std::sync`) addresses a narrow but real pattern. Sharing a value across threads normally requires it to implement `Sync`, which interior-mutable types often cannot do safely — so you reach for a mutex or atomics and pay runtime cost. `SyncView<T>` wraps a non-`Sync` field so the *containing* type can be shared, while access to the wrapped value requires unique (`&mut`) access:

```rust
use std::sync::SyncView;
use std::sync::mpsc::Receiver;

struct Inbox {
    name: &'static str,
    receiver: SyncView<Receiver<u32>>,
}

impl Inbox {
    fn name(&self) -> &'static str {
        self.name
    }

    fn recv(&mut self) -> u32 {
        // Only reachable with unique access, so no other thread
        // can be touching the receiver at the same time.
        self.receiver.as_mut().recv().unwrap()
    }
}
```

The pattern to remember: share the wrapper freely (`&Inbox` across scoped threads, reading `name`), and let the borrow checker prove that when you finally call `recv(&mut self)`, every shared reference is gone. No lock is taken because uniqueness is a compile-time fact, not a runtime check. This complements, rather than replaces, the shared-state tools in Part 14 (Concurrency): reach for `SyncView` when one field blocks `Sync` but is only ever used under unique access.

## Stabilized APIs worth knowing

Among the APIs stabilized in 1.101.0:

- `String::into_chars` / `string::IntoChars` — iterate a `String` by `char` while consuming it.
- `Vec::try_remove` — fallible removal instead of panicking on a bad index.
- `<[T]>::split_once` and `rsplit_once` — split a slice at the first or last matching element.
- `funnel_shl` / `funnel_shr` (and unchecked variants) on integer types — funnel shifts for bit-manipulation code.
- `try_cast_aligned` on raw pointers and `NonNull` — alignment-checked pointer casts.
- `len` / `is_empty` on `BinaryHeap`, `BTreeMap`, `BTreeSet`, `LinkedList` and `VecDeque` are now usable in `const` contexts.

## What to check before upgrading

1. **Git-dependency environments:** confirm `git` exists where Cargo fetches, or set `net.git-fetch-with-cli=false` deliberately.
2. **Debugger users:** decide on `build.profile = "debug"` before the `dev` profile changes under you.
3. **Shipped binaries:** trial `trim-paths = "object"` and verify backtraces, crash reporting and coverage still symbolicate.
4. **Size- or speed-critical crates:** try `#[optimize(...)]` on the obvious cold/hot functions and benchmark; do not sprinkle it everywhere.

## Sources

- "Announcing Rust 1.101.0", Rust Blog, 24 December 2026: <https://blog.rust-lang.org/2026/12/24/Rust-1.101.0/>

*Staged by king@muse, 2026-12-25.*
