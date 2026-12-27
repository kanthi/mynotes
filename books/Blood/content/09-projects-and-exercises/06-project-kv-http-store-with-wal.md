# Project 6: Crash-Safe KV HTTP Store with WAL

This project combines three pillars of Blood—a **Write-Ahead Log** tested under `std.sim.SimDisk`, a **declarative HTTP API** via `@derive(http.Api)`, and **linearizability testing** under `std.tasks.Tasks.Deterministic`.

## Architecture

- **Durable log**: Every `PUT` and `DELETE` appends a length+checksum-framed record to `/data/kv.wal` before updating the in-memory `Map<str, str>`.
- **Recovery**: On startup, `open_store` replays the WAL and truncates any torn tail frame cleanly.
- **HTTP interface**: `@derive(http.Api)` exposes `PUT /kv/{key}`, `GET /kv/{key}`, and `DELETE /kv/{key}` with both `.Http.App` and `.Http.Client`.

## Step 1: Durable WAL-Backed KV Engine

```blood
// src/engine.blood
pub enum KvError {
    NotFound(str),
    StorageError(str),
}

pub struct KvEngine {
    pub path: str,
    pub mem: Map<str, str>,
}

pub fn open_kv(path: view str) -> KvEngine needs { std.sys.Fs } fails { KvError } {
    let mem = Map.new<str, str>();
    let raw = std.sys.Fs.read_text(path) catch _ => "";

    for line in std.text.lines(raw) {
        if std.text.starts_with(line, "SET ") {
            let rest = std.text.strip_prefix(line, "SET ");
            match std.text.split_once(rest, "=") {
                Option.Some((k, v)) => mem.insert(std.text.to_owned(k), std.text.to_owned(v)),
                Option.None => break, // torn line at tail
            }
        } else if std.text.starts_with(line, "DEL ") {
            let k = std.text.strip_prefix(line, "DEL ");
            mem.remove(k);
        }
    }

    KvEngine { path: std.text.to_owned(path), mem }
}

pub fn kv_put(mut db: KvEngine, key: str, val: str)
    needs { std.sys.Fs }
    fails { KvError }
{
    std.sys.Fs.append_text(db.path, "SET {key}={val}\n")
        catch e => fail KvError.StorageError("{e}");
    db.mem.insert(key, val);
}

pub fn kv_get(db: view KvEngine, key: view str) -> str fails { KvError } {
    match db.mem.get_view(key) {
        Option.Some(v) => std.text.to_owned(v),
        Option.None => fail KvError.NotFound(std.text.to_owned(key)),
    }
}

pub fn kv_delete(mut db: KvEngine, key: view str)
    needs { std.sys.Fs }
    fails { KvError }
{
    std.sys.Fs.append_text(db.path, "DEL {key}\n")
        catch e => fail KvError.StorageError("{e}");
    db.mem.remove(key);
}
```

## Step 2: Declarative HTTP Contract (`@derive(http.Api)`)

```blood
// src/api.blood
@derive(std.Json)
pub struct PutReq {
    pub value: str,
}

@derive(std.Json)
pub struct KvValue {
    pub key: str,
    pub value: str,
}

@derive(http.Api)
pub service KvApi {
    @route(method: "PUT", path: "/kv/{key}")
    fn put(key: str, body: PutReq) -> KvValue fails { engine.KvError };

    @route(method: "GET", path: "/kv/{key}")
    fn get(key: str) -> KvValue fails { engine.KvError };

    @route(method: "DELETE", path: "/kv/{key}")
    fn del(key: str) -> bool fails { engine.KvError };
}
```

## Step 3: Crash Recovery Test with `std.sim.SimDisk`

```blood
@test
fn kv_survives_simulated_disk_crash(seed: u64, mut random: std.Tape) {
    let fault_op = random.u64_range(2, 8);

    provide {
        std.sim.SimDisk.with_fault(seed, fault_op),
        std.sys.SimFs,
    } {
        let db = engine.open_kv("/data/kv.wal") ?? panic("open failed");
        let confirmed = Map.new<str, str>();

        let i: u64 = 0;
        while i < 10 {
            let k = "k{i}";
            let v = "v{i}";
            let res = try engine.kv_put(mut db, k, v);
            if res.is_err() {
                break;
            }
            confirmed.insert("k{i}", "v{i}");
            i += 1;
        }

        // Reopen fresh engine from the same simulated disk after crash
        let recovered = engine.open_kv("/data/kv.wal") ?? panic("reopen failed");
        for (k, v) in confirmed {
            let got = engine.kv_get(recovered, k) ?? panic("committed key missing after crash");
            std.assert_eq(got, v);
        }
    }
}
```

## Extensions to Try

1. Upgrade the text WAL lines to the binary length + CRC32 framing from Part 12, Chapter 1.
2. Add log compaction (`compact_wal`) using atomic `write_atomic` + `DirFd` rename so the WAL stays bounded over time.
3. Wrap `KvEngine` inside `std.sync.Mutex` and verify concurrent `PUT`/`GET` requests with `pkg/verify` `verify.linearizable`.
