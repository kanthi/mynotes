# Consistent Hashing & Idempotency Keys

When scaling stateful services horizontally, two patterns keep data consistent across retries and cluster membership changes: **consistent hashing** (so adding or removing a node moves only $\approx 1/N$ of keys) and **idempotency keys** (so retried client writes never double-charge or duplicate records).

## Consistent Hash Ring with Virtual Nodes

Place each physical node at `vnodes` positions around a 64-bit ring, keep the ring sorted by token, and use binary search (`lower_bound`) to route any key to its clockwise successor in $O(\log(N \cdot V))$ time:

```blood
pub struct RingPoint {
    pub token: u64,
    pub node_id: str,
}

pub struct HashRing {
    pub points: Vec<RingPoint>,
}

fn hash_str64(s: view str) -> u64 {
    let h: u64 = 14695981039346656037;
    for b in std.text.bytes(s) {
        h = (h ^ (b as u64)) * 1099511628211;
    }
    h
}

pub fn add_node(mut ring: HashRing, node_id: view str, vnodes: u64) {
    let i: u64 = 0;
    while i < vnodes {
        let token = hash_str64("{node_id}#{i}");
        ring.points.push(RingPoint {
            token,
            node_id: std.text.to_owned(node_id),
        });
        i += 1;
    }
    ring.points.sort_by(|a, b| a.token.cmp(b.token));
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn route_key(ring: view HashRing, key: view str) -> Option<view str> {
    if ring.points.is_empty() {
        return Option.None;
    }
    let h = hash_str64(key);
    let lo: u64 = 0;
    let hi = ring.points.len();
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if ring.points.get_view(mid).token < h {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    let idx = if lo == ring.points.len() { 0 } else { lo };
    Option.Some(ring.points.get_view(idx).node_id)
}
```

## SQLite-Backed Idempotency Store

Store every client's `Idempotency-Key` alongside the serialized response in the same SQLite database transaction. If the client retries after a network timeout, return the cached response instead of re-executing the mutation:

```blood
@derive(sql.Row)
pub struct IdempotencyRow {
    pub key: str,
    pub response_json: str,
}

pub service IdempotencyStore {
    fn get_or_run(key: view str, compute: fn() -> str fails { str }) -> str fails { str };
}

pub layer SqliteIdempotency for IdempotencyStore needs { sql.Db } {
    fn init() fails { str } {
        sql.Db.exec(
            "CREATE TABLE IF NOT EXISTS idempotency_keys (" ++
            "  key TEXT PRIMARY KEY," ++
            "  response_json TEXT NOT NULL" ++
            ")"
        ) catch e => fail "{e}";
    }

    fn get_or_run(key: view str, compute: fn() -> str fails { str }) -> str fails { str } {
        let existing = sql.Db.query_optional<IdempotencyRow>(
            "SELECT key, response_json FROM idempotency_keys WHERE key = ?1",
            (key,),
        ) catch e => fail "{e}";

        match existing {
            Option.Some(row) => row.response_json,
            Option.None => {
                let res = compute()?;
                sql.Db.exec(
                    "INSERT INTO idempotency_keys (key, response_json) VALUES (?1, ?2)",
                    (key, res),
                ) catch e => fail "{e}";
                res
            }
        }
    }
}
```

## Testing Key Stability & Replay Idempotency

```blood
@test
fn idempotency_store_executes_side_effect_only_once() {
    provide {
        sql.sqlite.Memory,
        SqliteIdempotency,
    } {
        let runs: u64 = 0;
        let first = IdempotencyStore.get_or_run("req-abc-123", || {
            runs += 1;
            "{\"charge_id\": 99}"
        }) ?? panic("first call failed");

        let second = IdempotencyStore.get_or_run("req-abc-123", || {
            runs += 1;
            "{\"charge_id\": 100}"
        }) ?? panic("retry call failed");

        std.assert_eq(runs, 1);
        std.assert_eq(first, second);
    }
}
```
