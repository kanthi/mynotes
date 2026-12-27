# File Descriptors, Safe I/O & Write-Ahead Logs

Leaked file descriptors and half-written files are two of the oldest failure modes in systems code. Blood attacks both directly: `std.os.Fd` and `DirFd` are **linear types (`?Discard`)** that the compiler refuses to silently drop, and `std.sim.SimDisk` lets you test power-loss torn writes deterministically in unit tests.

![Crash-Safe Write-Ahead Log with SimDisk](../../images/diagram-wal-simdisk.svg)

## Linear File Descriptors & `DirFd` Traversal Safety

Because `std.os.Fd` is linear, every code path—normal return or `fails` early exit—must explicitly consume it via `close(move fd)` or guard it with `defer`:

```blood
pub enum IoError {
    OpenFailed(str),
    WriteFailed(str),
    SyncFailed(str),
}

pub fn write_atomic(dir: view std.os.DirFd, name: view str, payload: view Vec<u8>)
    needs { std.sys.Fs }
    fails { IoError }
{
    let tmp_name = "{name}.tmp";
    let fd = std.os.open_at(dir, tmp_name, std.os.O_WRONLY | std.os.O_CREAT | std.os.O_TRUNC)
        catch e => fail IoError.OpenFailed("{e}");
    defer std.os.close(move fd);

    std.os.write_all(mut fd, payload)
        catch e => fail IoError.WriteFailed("{e}");
    std.os.fsync(mut fd)
        catch e => fail IoError.SyncFailed("{e}");

    std.os.rename_at(dir, tmp_name, name)
        catch e => fail IoError.WriteFailed("{e}");
}
```

Using `DirFd` (`open_at`, `rename_at`) also prevents classic path-traversal bugs by anchoring operations to an already-opened directory handle rather than re-resolving string paths.

## Framed Write-Ahead Log (WAL)

A Write-Ahead Log appends immutable records before mutating in-memory state. Each record uses a 4-byte length prefix, payload bytes, and a 4-byte checksum so recovery can detect and truncate a partial tail record written right before a crash:

```blood
pub struct WalRecord {
    pub seq: u64,
    pub key: str,
    pub val: str,
}

pub fn checksum32(bytes: view Vec<u8>) -> u32 {
    let h: u32 = 2166136261;
    for b in bytes {
        h = (h ^ (b as u32)) * 16777619;
    }
    h
}

pub fn encode_frame(payload: view Vec<u8>) -> Vec<u8> {
    let out = Vec.with_capacity(8 + payload.len());
    let len = payload.len() as u32;
    let crc = checksum32(payload);
    std.bytes.push_u32_le(mut out, len);
    std.bytes.push_u32_le(mut out, crc);
    std.bytes.extend_view(mut out, payload);
    out
}

pub fn replay_frames(raw: view Vec<u8>) -> Vec<Vec<u8>> {
    let records = Vec.new<Vec<u8>>();
    let pos: u64 = 0;
    while pos + 8 <= raw.len() {
        let len = std.bytes.read_u32_le(raw, pos) as u64;
        let expected_crc = std.bytes.read_u32_le(raw, pos + 4);
        let body_start = pos + 8;
        let body_end = body_start + len;
        if body_end > raw.len() {
            // Torn write at tail: stop cleanly at last durable record.
            break;
        }
        let slice = raw.slice_view(body_start, body_end);
        if checksum32(slice) != expected_crc {
            // Corrupted tail frame: truncate here.
            break;
        }
        records.push(std.bytes.to_owned(slice));
        pos = body_end;
    }
    records
}
```

## Deterministic Crash Testing with `std.sim.SimDisk`

Instead of pulling power cords or hoping a flaky CI test triggers a partial write, inject faults deterministically with `std.sim.SimDisk` and `std.sys.SimFs`:

```blood
@test
fn wal_recovers_clean_prefix_after_simdisk_crash(seed: u64, mut random: std.Tape) {
    let fault_at = random.u64_range(1, 10);

    provide {
        std.sim.SimDisk.with_fault(seed, fault_at),
        std.sys.SimFs,
    } {
        let committed = Vec.new<Vec<u8>>();
        let i: u64 = 0;
        while i < 12 {
            let payload = std.text.into_bytes("entry-{i}");
            let frame = encode_frame(payload);
            let res = try std.sys.Fs.append_bytes("/data/wal.log", frame);
            if res.is_err() {
                break;
            }
            committed.push(payload);
            i += 1;
        }

        let disk_bytes = std.sys.Fs.read_bytes("/data/wal.log") ?? Vec.new<u8>();
        let recovered = replay_frames(disk_bytes);

        // Every recovered record must match the committed prefix in order.
        std.assert(recovered.len() <= committed.len());
        let j: u64 = 0;
        while j < recovered.len() {
            std.assert_eq(recovered.get(j), committed.get(j));
            j += 1;
        }
    }
}
```

If any seed breaks prefix integrity, Blood shrinks the schedule and prints a `--replay bt1_...` token to reproduce the exact torn write on demand.
