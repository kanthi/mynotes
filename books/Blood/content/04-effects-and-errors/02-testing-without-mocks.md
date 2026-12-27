# Tutorial: Testing Without Mocks & Fault Injection

One of the hardest bugs to test in systems software is **partial I/O failure**: what happens if a write fails halfway through because the disk returns `EIO` or runs out of space? Does your application corrupt the existing file, or preserve the previous good state?

In this tutorial—adapted directly from the official interactive demo on [blood-lang.org](https://blood-lang.org/)—we write `save_note` once and run it across three completely different environments without changing a single line of business logic:

1. **Production (`main`):** Real OS filesystem (`SystemFs`) and live wall clock (`Clock.Live`).
2. **Fast Unit Test (`MemFs` + `Clock.Fixed`):** In-memory filesystem and a deterministic clock fixed at `0`.
3. **Fault-Injection Test (`SimDisk` + `SimFs` + `Clock.Fixed`):** A simulated block device configured to inject an `EIO` failure on the second write.

## Step 1: Write the Capability-Typed Function

`save_note` reads the current timestamp from `std.sys.Clock`, atomically writes the note body via `std.sys.Fs.write_atomic`, and returns the timestamp:

```blood
fn save_note(path: str, body: [u8]) -> u64
    needs { std.sys.Fs, std.sys.Clock }
    fails { std.sys.IoError }
{
    let ts = std.sys.Clock.now()
    std.sys.Fs.write_atomic(path, body)?
    ts
}
```

Because `write_atomic` writes to a temporary file and renames it into place, an I/O error during the second write should leave the original file untouched.

## Step 2: Run Against the Real OS in `main`

In `pub fn main()`, the default live system layers (`SystemFs` and `Clock.Live`) satisfy `std.sys.Fs` and `std.sys.Clock`:

```blood
pub fn main() needs { std.sys.Fs, std.sys.Clock } fails { std.sys.IoError } {
    let _ = save_note("a.txt", b"hi")?
}
```

## Step 3: Fast In-Memory Unit Test

In a unit test, `provide` replaces the disk with `std.sys.MemFs` and the clock with `std.sys.Clock.Fixed` (which always returns `0`):

```blood
test "save a note" {
    provide { std.sys.MemFs, std.sys.Clock.Fixed } {
        assert save_note("/a.txt", b"hi")? == 0
        assert std.sys.Fs.read_text("/a.txt")? == "hi"
    }
}
```

Notice that `save_note` returns `0` deterministically—there is no need to assert `ts > 0` or fuzz-match wall-clock timestamps.

## Step 4: Deterministic Disk Fault Injection with `SimDisk` & `SimFs`

Now verify that `save_note` truly preserves the original file when the disk fails on a subsequent write. Provide `std.sim.SimDisk`, `std.sys.SimFs`, and `std.sys.Clock.Fixed`, then arm a fault trigger with `std.sim.Disk.faults(.{ eio_at: 2, space: 0 })`:

```blood
test "a failed save keeps the original note" {
    provide { std.sim.SimDisk, std.sys.SimFs, std.sys.Clock.Fixed } {
        std.sys.Fs.write("/note", b"first")?

        // Inject an I/O error on the 2nd disk write
        std.sim.Disk.faults(.{ eio_at: 2, space: 0 })

        let saved = try save_note("/note", b"second")
        assert saved is .Err

        // Because save_note uses write_atomic, the original content survives intact
        assert std.sys.Fs.read_text("/note")? == "first"
    }
}
```

### Why This Beats Traditional Mocking

| Aspect | Traditional Mocking Frameworks | Blood `needs` + `provide` |
| :--- | :--- | :--- |
| **Boilerplate** | Wrapper traits, mock structs, expectation builders | Zero wrappers—swap `MemFs` or `SimFs` in one line |
| **Fidelity** | Mock returns hardcoded stubs; misses atomic-rename semantics | `SimFs` + `SimDisk` simulates real filesystem & fault semantics |
| **Runtime overhead** | Dynamic dispatch (`dyn Trait`) or virtual calls | Statically resolved at compile time |
| **Test isolation** | Shared `/tmp` files or env vars cause parallel test flakes | Every `provide` block gets an isolated lexical filesystem |

## Next Steps

In [Part 5: Structured Concurrency & Built-In Verification](../05-concurrency-and-verification/01-structured-concurrency.md), we apply the exact same `provide` superpower to concurrent tasks (`Tasks.Deterministic`), seeded property shrinking (`std.Tape`), and finite-state model checking (`pkg/verify`).
