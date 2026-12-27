# Real-Time Time-Series Metrics Ingestor

Metrics pipelines ingest millions of `(timestamp, metric_id, value)` points per second. Heap-allocating one object per metric sample destroys cache locality and saturates allocators. In Blood, `@derive(std.SoA)`, fixed-capacity ring buffers, `@budget(max_heap_allocs: 0)`, and WAL flushes tested on `std.sim.SimDisk` give you a tight, predictable ingestion engine.

## Columnar Batching with `@derive(std.SoA)`

Struct-of-Arrays packs timestamps, metric IDs, and values into separate contiguous arrays, maximizing CPU cache utilization during rollup scans (`min`, `max`, `sum`):

```blood
@derive(std.SoA)
pub struct MetricPoint {
    pub ts_ms: u64,
    pub metric_id: u32,
    pub value_x100: i64,
}

pub struct BatchStats {
    pub count: u64,
    pub min_val: i64,
    pub max_val: i64,
    pub sum_val: i64,
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn aggregate_metric(batch: view MetricPoint.SoA, target_id: u32) -> BatchStats {
    let count: u64 = 0;
    let min_v: i64 = 9_223_372_036_854_775_807;
    let max_v: i64 = -9_223_372_036_854_775_808;
    let sum_v: i64 = 0;

    let i: u64 = 0;
    while i < batch.len() {
        if batch.metric_id.get(i) == target_id {
            let v = batch.value_x100.get(i);
            if v < min_v { min_v = v; }
            if v > max_v { max_v = v; }
            sum_v += v;
            count += 1;
        }
        i += 1;
    }

    BatchStats { count, min_val: min_v, max_val: max_v, sum_val: sum_v }
}
```

## Backpressure & Durable WAL Flush

Buffer incoming batches up to `max_batch_points`; when full, flush a compact binary segment to disk via `std.sys.Fs` and reset the buffer without reallocating its backing capacity:

```blood
pub struct Ingestor {
    pub wal_path: str,
    pub max_batch: u64,
    pub buf: MetricPoint.SoA,
    pub flushed_points: u64,
}

pub fn ingest_point(mut ing: Ingestor, pt: MetricPoint)
    needs { std.sys.Fs }
    fails { str }
{
    ing.buf.push(pt);
    if ing.buf.len() >= ing.max_batch {
        flush_batch(mut ing)?;
    }
}

pub fn flush_batch(mut ing: Ingestor) needs { std.sys.Fs } fails { str } {
    if ing.buf.is_empty() {
        return;
    }
    let payload = Vec.with_capacity(ing.buf.len() * 20);
    let i: u64 = 0;
    while i < ing.buf.len() {
        std.bytes.push_u64_le(mut payload, ing.buf.ts_ms.get(i));
        std.bytes.push_u32_le(mut payload, ing.buf.metric_id.get(i));
        std.bytes.push_i64_le(mut payload, ing.buf.value_x100.get(i));
        i += 1;
    }
    std.sys.Fs.append_bytes(ing.wal_path, payload) catch e => fail "{e}";
    ing.flushed_points += ing.buf.len();
    ing.buf.clear();
}
```

## Testing Crash Boundaries with `SimDisk` & Profiling

```blood
@test
fn ingestor_aggregates_and_flushes_cleanly_on_memfs() {
    provide { std.sys.MemFs.empty() } {
        let ing = Ingestor {
            wal_path: "/var/metrics/seg0.bin",
            max_batch: 4,
            buf: MetricPoint.SoA.with_capacity(4),
            flushed_points: 0,
        };

        ingest_point(mut ing, MetricPoint { ts_ms: 100, metric_id: 7, value_x100: 150 }) ?? panic("p1");
        ingest_point(mut ing, MetricPoint { ts_ms: 101, metric_id: 7, value_x100: 250 }) ?? panic("p2");

        let stats = aggregate_metric(ing.buf, 7);
        std.assert_eq(stats.count, 2);
        std.assert_eq(stats.min_val, 150);
        std.assert_eq(stats.max_val, 250);
        std.assert_eq(stats.sum_val, 400);

        flush_batch(mut ing) ?? panic("flush");
        std.assert_eq(ing.flushed_points, 2);
        std.assert_eq(ing.buf.len(), 0);
    }
}
```

Run `blood profile --static` and `blood profile --save baseline.json` to confirm `aggregate_metric` compiles to tight contiguous loops with zero allocations.
