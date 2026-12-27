# HTTP Resilience, Middleware & Reverse Proxies

Production HTTP services spend most of their time protecting downstream systems from thundering herds, slow replicas, and cascading timeouts. In Blood, each resilience mechanism—rate limiting, `SingleFlight` coalescing, `with_timeout`, and hedged `race_ok` fan-out—composes as a clean `layer` that you can test in-memory via `http.Call.Loopback`.

![Composable HTTP Resilience Pipeline](../../images/diagram-http-resilience.svg)

## Coalescing Thundering Herds with `SingleFlight`

When a popular cache key expires, 100 simultaneous requests should not hammer the database with 100 identical queries. `SingleFlight` deduplicates in-flight calls by key so only one upstream fetch executes while the other 99 callers share its result:

```blood
pub service CatalogBackend {
    fn fetch_item(id: u64) -> str fails { str };
}

pub struct CoalescingCatalog {
    flight: std.sync.SingleFlight<u64, str>,
}

pub fn get_item_coalesced(
    mut svc: CoalescingCatalog,
    id: u64,
) -> str needs { CatalogBackend } fails { str } {
    svc.flight.do_call(id, || CatalogBackend.fetch_item(id))
}
```

## Hedged Upstream Requests with `with_timeout` + `race_ok`

In a reverse proxy or API gateway with multiple healthy replicas, hedging sends the request to two backends (or starts a backup after a brief delay) and returns the first successful response while automatically cancelling the slower branch:

```blood
pub service UpstreamPool {
    fn call_replica(replica: view str, path: view str) -> str fails { str };
}

pub fn hedged_get(path: view str) -> str needs { UpstreamPool } fails { str } {
    std.tasks.with_timeout(250, || {
        std.tasks.race_ok(
            || UpstreamPool.call_replica("replica-a", path),
            || UpstreamPool.call_replica("replica-b", path),
        )
    }) catch _ => fail "upstream timeout or all replicas failed"
}
```

Because `race_ok` is built on structured concurrency, the losing replica task is cancelled and cleaned up before `hedged_get` returns—no background goroutine or socket leak is possible.

## Middleware Composition via Service Layers

Instead of nested closure chains that obscure which dependencies a handler needs, wrap one `layer` around another so every middleware declares its exact `needs { ... }`:

```blood
pub service Metrics {
    fn inc_counter(name: view str);
}

pub layer InstrumentedCatalog for CatalogBackend needs { Metrics, UpstreamPool } {
    fn fetch_item(id: u64) -> str fails { str } {
        Metrics.inc_counter("catalog.requests");
        let res = try hedged_get("/items/{id}");
        match res {
            Result.Ok(body) => {
                Metrics.inc_counter("catalog.ok");
                body
            }
            Result.Err(e) => {
                Metrics.inc_counter("catalog.err");
                fail e;
            }
        }
    }
}
```

## Testing the Full Proxy Stack with `http.Call.Loopback`

```blood
@test
fn hedged_request_succeeds_when_one_replica_fails(seed: u64) {
    layer FlakyPool for UpstreamPool {
        fn call_replica(replica: view str, path: view str) -> str fails { str } {
            if replica == "replica-a" {
                fail "503 overloaded";
            }
            "ok:{path}"
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        FlakyPool,
    } {
        let body = hedged_get("/v1/health") ?? panic("backup replica should succeed");
        std.assert_eq(body, "ok:/v1/health");
    }
}
```

Swap `FlakyPool` for a real `http.Client` layer in `main.blood`, and the exact same `InstrumentedCatalog` and `hedged_get` code runs in production without a single mock library.
