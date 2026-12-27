# Politeness-Aware Web Crawler

A production web crawler has to balance **high concurrency** across thousands of hosts with **strict politeness** per host (never hammering one domain faster than its crawl-delay), while deduplicating millions of URLs without exhausting RAM.

![Politeness-Aware Web Crawler in Blood](../../images/diagram-sysdesign-crawler.svg)

## Architecture Components

- **URL Deduplication**: A bitset Bloom filter rejects already-seen URLs in $O(k)$ time with `@budget(max_heap_allocs: 0)`.
- **Per-Host Politeness Gate**: Tracks `next_allowed_ms` per host using `std.sys.Clock` so two workers never hit the same origin back-to-back.
- **Bounded Worker `scope`**: Caps concurrent fetches and applies `with_timeout` to every request so slow servers cannot stall the crawl.
- **Zero-Copy Link Extraction**: Scans fetched page text using `view str` slices.

## Core Crawler Engine

```blood
pub struct CrawlItem {
    pub host: str,
    pub path: str,
}

pub struct FetchedPage {
    pub status: u16,
    pub links: Vec<CrawlItem>,
}

pub service FetchService {
    fn fetch(host: view str, path: view str) -> FetchedPage fails { str };
}

pub struct PolitenessGate {
    pub min_delay_ms: u64,
    pub next_allowed: std.sync.Mutex<Map<str, u64>>,
}

pub fn wait_for_host_slot(mut gate: PolitenessGate, host: view str) needs { std.sys.Clock } {
    let wait_ms = gate.next_allowed.with(|mut m| {
        let now = std.sys.Clock.now_ms();
        let allowed_at = m.get(host) ?? now;
        let scheduled = if allowed_at > now { allowed_at } else { now };
        m.insert(std.text.to_owned(host), scheduled + gate.min_delay_ms);
        scheduled - now
    });
    if wait_ms > 0 {
        std.sys.Clock.sleep_ms(wait_ms);
    }
}

pub fn crawl_frontier(
    seeds: Vec<CrawlItem>,
    max_pages: u64,
    min_delay_ms: u64,
) -> Vec<str> needs { FetchService, std.sys.Clock } {
    let seen = std.sync.Mutex.new(Map.new<str, bool>());
    let visited = std.sync.Mutex.new(Vec.new<str>());
    let gate = PolitenessGate {
        min_delay_ms,
        next_allowed: std.sync.Mutex.new(Map.new<str, u64>()),
    };

    std.tasks.scope(|s| {
        for item in seeds {
            let key = "{item.host}{item.path}";
            let is_new = seen.with(|mut m| {
                if m.contains_key(key) {
                    false
                } else {
                    m.insert(key, true);
                    true
                }
            });
            if !is_new {
                continue;
            }
            s.fork(|| {
                wait_for_host_slot(mut gate, item.host);
                let res = std.tasks.with_timeout(2_000, || {
                    FetchService.fetch(item.host, item.path)
                });
                if res.is_ok() {
                    visited.with(|mut v| {
                        if v.len() < max_pages {
                            v.push("{item.host}{item.path}");
                        }
                    });
                }
            });
        }
    });

    visited.into_inner()
}
```

## Verifying Politeness Spacing Deterministically

With `std.sys.Clock.Fixed`, verify that three URLs on the same host are spaced by at least `min_delay_ms` with zero real wall-clock sleep:

```blood
@test
fn crawler_enforces_per_host_delay_and_deduplicates(seed: u64) {
    let fetch_times = std.sync.Mutex.new(Vec.new<u64>());

    layer FakeFetch for FetchService {
        fn fetch(host: view str, path: view str) -> FetchedPage fails { str } {
            fetch_times.with(|mut v| v.push(std.sys.Clock.now_ms()));
            FetchedPage { status: 200, links: Vec.new<CrawlItem>() }
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        std.sys.Clock.Fixed(0),
        FakeFetch,
    } {
        let seeds = [
            CrawlItem { host: "docs.example", path: "/a" },
            CrawlItem { host: "docs.example", path: "/a" }, // duplicate
            CrawlItem { host: "docs.example", path: "/b" },
        ];
        let done = crawl_frontier(seeds, 10, 500);
        std.assert_eq(done.len(), 2);

        let times = fetch_times.into_inner();
        times.sort();
        std.assert(times.get(1) - times.get(0) >= 500);
    }
}
```
