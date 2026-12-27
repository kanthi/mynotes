# Project 5: Concurrent Site & Health Checker

Checking dozens of service endpoints sequentially wastes seconds waiting on network I/O. In this project, you build a concurrent health checker using Blood's structured `scope`, per-probe `with_timeout` deadlines, and a `ProbeClient` service layer so the entire concurrent fan-out runs deterministically under `std.tasks.Tasks.Deterministic`.

## Step 1: Probe Contract & Result Types

```blood
// src/probe.blood
@derive(std.Json)
pub struct Target {
    pub name: str,
    pub endpoint: str,
}

@derive(std.Json)
pub struct ProbeResult {
    pub name: str,
    pub endpoint: str,
    pub healthy: bool,
    pub status_code: u16,
    pub detail: str,
}

pub service ProbeClient {
    fn get_status(endpoint: view str) -> u16 fails { str };
}
```

## Step 2: Concurrent Fan-Out with `scope` and `with_timeout`

Probe all targets concurrently inside a lexical `scope`. Each target gets a strict millisecond timeout so a hung upstream never stalls the entire check:

```blood
// src/checker.blood
pub fn check_one(t: view probe.Target, timeout_ms: u64) -> probe.ProbeResult
    needs { probe.ProbeClient }
{
    let res = std.tasks.with_timeout(timeout_ms, || {
        probe.ProbeClient.get_status(t.endpoint)
    });

    match res {
        Result.Ok(code) => probe.ProbeResult {
            name: std.text.to_owned(t.name),
            endpoint: std.text.to_owned(t.endpoint),
            healthy: code >= 200 && code < 300,
            status_code: code,
            detail: "ok",
        },
        Result.Err(msg) => probe.ProbeResult {
            name: std.text.to_owned(t.name),
            endpoint: std.text.to_owned(t.endpoint),
            healthy: false,
            status_code: 0,
            detail: "{msg}",
        },
    }
}

pub fn check_all(targets: view Vec<probe.Target>, timeout_ms: u64) -> Vec<probe.ProbeResult>
    needs { probe.ProbeClient }
{
    let results = std.sync.Mutex.new(Vec.with_capacity(targets.len()));

    std.tasks.scope(|s| {
        for t in targets {
            s.fork(|| {
                let r = check_one(t, timeout_ms);
                results.with(|mut vec| vec.push(move r));
            });
        }
    });

    results.into_inner()
}
```

## Step 3: Deterministic Multi-Target Tests

```blood
@test
fn concurrent_checker_classifies_mixed_endpoints(seed: u64) {
    layer FakeProbe for probe.ProbeClient {
        fn get_status(endpoint: view str) -> u16 fails { str } {
            if std.text.contains(endpoint, "down") {
                fail "connection refused";
            }
            if std.text.contains(endpoint, "degraded") {
                return 503;
            }
            200
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        FakeProbe,
    } {
        let targets = [
            probe.Target { name: "api", endpoint: "api.internal/health" },
            probe.Target { name: "billing", endpoint: "billing-degraded.internal/health" },
            probe.Target { name: "search", endpoint: "search-down.internal/health" },
        ];

        let out = check_all(targets, 1_000);
        std.assert_eq(out.len(), 3);

        let healthy_count: u64 = 0;
        for r in out {
            if r.healthy {
                healthy_count += 1;
            }
        }
        std.assert_eq(healthy_count, 1);
    }
}
```

## Extensions to Try

1. Add a `--concurrency N` semaphore limit so checking 500 endpoints never exceeds `N` simultaneous sockets.
2. Add JSON output (`@derive(std.Json)`) and exit with status `1` if any target has `healthy == false` so the tool drops straight into CI pipelines.
