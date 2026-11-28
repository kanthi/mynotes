---
title: 'Project: Multi-Crate Rust LSM-Tree + MVCC Engine with Fuzzing'
---

# Project: Multi-Crate Rust LSM-Tree + MVCC Engine with Fuzzing

Build a multi-crate **Tokio** transactional storage engine in Rust combining a **Log-Structured Merge-Tree (LSM-Tree)** with **Multi-Version Concurrency Control (MVCC)** snapshot isolation, exposed over **`tonic` gRPC** and **`axum` WebSockets**, and hardened against corruption and race bugs with **`proptest`** and **`cargo-fuzz`**.

## Cargo Workspace Layout

```text
lsm-mvcc-db/
├── Cargo.toml                  # Workspace: engine, proto, server, fuzz
├── crates/
│   ├── engine/                 # WAL, MemTable (SkipList/BTreeMap), SSTable + Bloom filter, MVCC Txn
│   ├── proto/                  # Protobuf schema + tonic generated client/server
│   └── server/                 # Tokio daemon exposing gRPC + WebSocket watch streams
└── fuzz/
    └── fuzz_targets/
        └── fuzz_wal_recovery.rs
```

## Step 1: MVCC Versioned Keys & Snapshot Isolation (`crates/engine/`)

Encode keys internally as `(user_key, u64::MAX - commit_ts)` so lexicographical scans visit the newest version first, allowing lock-free point-in-time snapshot reads at `read_ts`:

```rust
use std::collections::{BTreeMap, HashMap};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, RwLock};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Value {
    Put(Vec<u8>),
    Tombstone,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct VersionedKey {
    pub key: Vec<u8>,
    pub rev_ts: u64, // u64::MAX - ts so newest version sorts first
}

pub struct MvccStore {
    next_ts: AtomicU64,
    // In production: MemTable + immutable L0..Ln SSTables + WAL
    memtable: Arc<RwLock<BTreeMap<VersionedKey, Value>>>,
}

impl MvccStore {
    pub fn new() -> Self {
        Self {
            next_ts: AtomicU64::new(1),
            memtable: Arc::new(RwLock::new(BTreeMap::new())),
        }
    }

    pub fn begin_read_ts(&self) -> u64 {
        self.next_ts.load(Ordering::SeqCst)
    }

    pub fn commit_batch(&self, writes: HashMap<Vec<u8>, Option<Vec<u8>>>) -> u64 {
        let ts = self.next_ts.fetch_add(1, Ordering::SeqCst) + 1;
        let rev_ts = u64::MAX - ts;
        let mut guard = self.memtable.write().expect("lock poisoned");
        for (key, val) in writes {
            let v = match val {
                Some(bytes) => Value::Put(bytes),
                None => Value::Tombstone,
            };
            guard.insert(VersionedKey { key, rev_ts }, v);
        }
        ts
    }

    pub fn get_at(&self, key: &[u8], read_ts: u64) -> Option<Vec<u8>> {
        let min_rev = u64::MAX - read_ts;
        let start = VersionedKey { key: key.to_vec(), rev_ts: min_rev };
        let guard = self.memtable.read().expect("lock poisoned");
        for (vk, val) in guard.range(start..) {
            if vk.key != key {
                break;
            }
            return match val {
                Value::Put(bytes) => Some(bytes.clone()),
                Value::Tombstone => None,
            };
        }
        None
    }
}
```

## Step 2: Property-Based Testing (`proptest`) & `cargo-fuzz`

Verify model equivalence against an oracle `BTreeMap` across randomized `Put`, `Delete`, `Snapshot`, and `Compaction` sequences with `proptest`, and fuzz the binary WAL/SSTable decoder with `cargo-fuzz` to eliminate panics on truncated or bit-flipped disk pages:

```rust
// crates/engine/tests/mvcc_proptest.rs
use proptest::prelude::*;
use std::collections::HashMap;

proptest! {
    #[test]
    fn snapshot_reads_never_see_future_commits(
        k in prop::collection::vec(any::<u8>(), 1..16),
        v1 in prop::collection::vec(any::<u8>(), 1..32),
        v2 in prop::collection::vec(any::<u8>(), 1..32),
    ) {
        let store = lsm_engine::MvccStore::new();
        let ts1 = store.commit_batch(HashMap::from([(k.clone(), Some(v1.clone()))]));
        let snap1 = store.begin_read_ts();
        let _ts2 = store.commit_batch(HashMap::from([(k.clone(), Some(v2))]));

        prop_assert_eq!(store.get_at(&k, snap1), Some(v1));
        prop_assert!(ts1 <= snap1);
    }
}
```

```rust
// fuzz/fuzz_targets/fuzz_wal_recovery.rs
#![no_main]
use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| {
    // Must return Ok(...) or Err(CorruptWal), never panic or OOM on arbitrary bytes
    let _ = lsm_engine::wal::decode_records(data);
});
```

## Step 3: Async `tonic` gRPC & `axum` WebSocket API (`crates/server/`)

Wrap the `MvccStore` in an `Arc` shared across:
- A `tonic` gRPC service (`Get`, `Put`, `BeginSnapshot`, `Commit`) running on HTTP/2.
- An `axum` WebSocket endpoint (`/v1/watch`) subscribed to a `tokio::sync::broadcast` commit stream for live change-data-capture (CDC) consumers.

## Acceptance Drills

- Run `cargo test --workspace` with `proptest` generating 1,000+ interleaved transaction/compaction histories and verify zero divergence from the linearizable reference map.
- Execute `cargo +nightly fuzz run fuzz_wal_recovery -- -max_total_time=60` and confirm zero panics or unbounded allocations on malformed WAL frames.
- Kill the server with `SIGKILL` mid-batch, restart, and verify WAL replay restores every committed `ts` while discarding incomplete tail records.
