# Project 9: Concurrent HTTP Load Tester

Building a load tester (`bload`) exercises high-throughput concurrency, `@derive(std.SoA)` data-oriented sample storage, and zero-allocation percentile calculation.

## Step 1: Data-Oriented Telemetry with `@derive(std.SoA)`

Storing per-request samples in a Struct-of-Arrays layout packs all `latency_us` values contiguously in memory so sorting and percentile scans stay inside CPU cache lines:

```blood
// src/metrics.blood
@derive(std.SoA)
pub struct Sample {
    pub latency_us: u64,
    pub status: u16,
    pub ok: bool,
}

@derive(std.Json)
pub struct LoadSummary {
    pub total: u64,
    pub succeeded: u64,
    pub failed: u64,
    pub p50_us: u64,
    pub p95_us: u64,
    pub p99_us: u64,
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn percentile(sorted: view Vec<u64>, pct: u64) -> u64 {
    if sorted.is_empty() {
        return 0;
    }
    let idx = ((sorted.len() - 1) * pct) / 100;
    sorted.get(idx)
}
```

## Step 2: Concurrent Worker Pool & Timing

```blood
// src/load.blood
pub service LoadTarget {
    fn send_once(endpoint: view str) -> u16 fails { str };
}

pub fn run_load(
    endpoint: view str,
    workers: u64,
    requests_per_worker: u64,
) -> metrics.LoadSummary needs { LoadTarget, std.sys.Clock } {
    let latencies = std.sync.Mutex.new(Vec.with_capacity(workers * requests_per_worker));
    let ok_count = std.sync.Mutex.new(0 as u64);
    let err_count = std.sync.Mutex.new(0 as u64);

    std.tasks.scope(|s| {
        let w: u64 = 0;
        while w < workers {
            s.fork(|| {
                let i: u64 = 0;
                while i < requests_per_worker {
                    let start = std.sys.Clock.now_us();
                    let res = try LoadTarget.send_once(endpoint);
                    let elapsed = std.sys.Clock.now_us() - start;

                    latencies.with(|mut v| v.push(elapsed));
                    match res {
                        Result.Ok(code) if code >= 200 && code < 400 => {
                            ok_count.with(|mut c| c += 1);
                        }
                        _ => {
                            err_count.with(|mut c| c += 1);
                        }
                    }
                    i += 1;
                }
            });
            w += 1;
        }
    });

    let all_lat = latencies.into_inner();
    all_lat.sort();

    let succeeded = ok_count.into_inner();
    let failed = err_count.into_inner();

    metrics.LoadSummary {
        total: succeeded + failed,
        succeeded,
        failed,
        p50_us: metrics.percentile(all_lat, 50),
        p95_us: metrics.percentile(all_lat, 95),
        p99_us: metrics.percentile(all_lat, 99),
    }
}
```

## Step 3: Deterministic Benchmark Test

```blood
@test
fn load_tester_computes_exact_totals_and_percentiles(seed: u64) {
    layer FastTarget for LoadTarget {
        fn send_once(endpoint: view str) -> u16 fails { str } {
            200
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        std.sys.Clock.Fixed(1_000),
        FastTarget,
    } {
        let summary = run_load("api.internal/ping", 4, 25);
        std.assert_eq(summary.total, 100);
        std.assert_eq(summary.succeeded, 100);
        std.assert_eq(summary.failed, 0);
        std.assert_eq(summary.p99_us, 0);
    }
}
```

## Profiling `bload` Itself

Run `blood profile --static` and `blood profile --save baseline.json` on your load tester to verify that sample collection introduces negligible overhead compared to the target service you are measuring.
