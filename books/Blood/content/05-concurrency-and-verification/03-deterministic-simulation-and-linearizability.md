# Deterministic Simulation & Linearizability

Systems like FoundationDB and TigerBeetle popularized **Deterministic Simulation Testing (DST)**: running unmodified distributed or storage code inside a single-threaded, seed-driven simulator where clocks, disks, task schedulers, and network loops are completely deterministic. In most languages, building a DST harness requires months of custom abstraction plumbing. In Blood, **every piece of the DST stack is a first-party `provide` layer**.

![Deterministic Simulation Stack in Blood](../../images/diagram-deterministic-sim.svg)

## Stacking Simulation Layers in One `provide` Block

Because Blood functions declare their capabilities in `needs { ... }`, you can combine virtual time, deterministic task scheduling, simulated disks, and loopback HTTP in a single lexical block:

- **`std.tasks.Tasks.Deterministic`:** Replaces OS threads with deterministic virtual-time fibers—`sleep`, `race`, and `with_timeout` execute instantly in virtual time.
- **`std.sys.Clock.Fixed` (or `Clock.Test`):** Eliminates wall-clock jitter and makes timestamp assertions exact.
- **`std.sim.SimDisk` + `std.sys.SimFs`:** Injects reproducible `eio_at` I/O faults and `space: 0` out-of-space errors to verify crash-safe atomic writes.
- **`http.Call.Loopback`:** Exercises full `@derive(http.Api)` routing and JSON serialization without opening TCP sockets.

```blood
fn replicated_save(path: str, payload: [u8]) -> str
    needs { std.sys.Fs, std.sys.Clock, std.tasks.Tasks }
    fails { std.sys.IoError }
{
    let winner = race {
        {
            std.tasks.sleep(std.time.millis(50))?
            "slow-mirror"
        },
        {
            std.tasks.sleep(std.time.millis(5))?
            std.sys.Fs.write_atomic(path, payload)?
            "fast-primary"
        },
    }
    winner
}

test "deterministic simulation of raced write + fault injection" {
    provide { std.sim.SimDisk, std.sys.SimFs, std.sys.Clock.Fixed, std.tasks.Tasks.Deterministic } {
        std.sys.Fs.write("/state.bin", b"v1")?

        // First write succeeds via fast-primary in 5ms virtual time
        let ok_winner = replicated_save("/state.bin", b"v2")?
        assert ok_winner == "fast-primary"
        assert std.sys.Fs.read_text("/state.bin")? == "v2"

        // Inject EIO on next disk write and verify rollback preserves v2
        std.sim.Disk.faults(.{ eio_at: 2, space: 0 })
        let failed = try replicated_save("/state.bin", b"v3")
        assert failed is .Err
        assert std.sys.Fs.read_text("/state.bin")? == "v2"
    }
}
```

## Conformance, Linearizability & Mutation Testing (`pkg/verify`)

Beyond finite-state `explore` / `liveness` proofs, `pkg/verify` ships three advanced verification engines:

1. **Model Conformance (`conform` with `Sut<S, A>`):** Drives your real implementation alongside an abstract reference `Model<S, A>`, asserting that every concrete operation produces the exact state transitions and return values predicted by the specification.
2. **Linearizability (`linearizable`):** Runs concurrent operations against a shared data structure or service and verifies that every concurrent history is equivalent to some valid sequential execution order—with deterministic replay on any violation.
3. **Mutation Testing (`verify.breaks(mutant, proof, ...).assert_caught()`):** Intentionally injects a mutant (buggy variant) and asserts that your verification proof actually catches it. This guards against vacuous tests or under-constrained invariants.

> [!TIP]
> Whenever a property or simulation test fails, save the printed `--replay bt1_...` token in a regression test or issue report. Anyone on your team (or in CI) can reproduce the exact failure schedule and inspect the last 256 VM events with `blood test --trace <TOKEN>`.

## Next Steps

See how `@derive` generates JSON, CLI, SQL, SoA, and HTTP layers on top of this same capability system in [Part 6: Metaprogramming & Batteries-Included Stack](../06-metaprogramming-and-batteries/01-compile-time-derive.md).
