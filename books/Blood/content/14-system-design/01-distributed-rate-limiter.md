# Distributed Rate Limiter

A gateway rate limiter sits in front of every API request, so it must add **microseconds of latency**, enforce **hard burst invariants**, and degrade gracefully if the central quota store slows down.

## Architecture & Invariants

- **Local fast path**: Each edge node caches a per-tenant quota lease in memory (`Map<str, LocalQuota>`) and checks requests with `@budget(max_heap_allocs: 0)` when the tenant key is already warm.
- **Batch lease refill**: When local tokens run low, `SingleFlight` coalesces concurrent refill requests for the same tenant into a single RPC to the central `QuotaStore`.
- **Hard invariant**: Across any window $W$, total admitted requests across all edge nodes never exceed `global_limit + burst_allowance`.

## Core Implementation

```blood
pub struct TenantPolicy {
    pub tenant_id: str,
    pub max_per_window: u64,
    pub window_ms: u64,
    pub batch_size: u64,
}

pub struct LocalQuota {
    pub remaining: u64,
    pub window_end_ms: u64,
}

pub service QuotaStore {
    fn lease_tokens(tenant_id: view str, want: u64, now_ms: u64) -> (u64, u64) fails { str };
}

pub struct EdgeLimiter {
    pub cache: std.sync.Mutex<Map<str, LocalQuota>>,
    pub refills: std.sync.SingleFlight<str, (u64, u64)>,
}

pub fn check_admit(
    mut lim: EdgeLimiter,
    policy: view TenantPolicy,
) -> bool needs { QuotaStore, std.sys.Clock } {
    let now = std.sys.Clock.now_ms();

    let fast_ok = lim.cache.with(|mut m| {
        match m.get_mut(policy.tenant_id) {
            Option.Some(q) if now < q.window_end_ms && q.remaining > 0 => {
                q.remaining -= 1;
                true
            }
            _ => false,
        }
    });
    if fast_ok {
        return true;
    }

    // Coalesce concurrent refills for the same tenant via SingleFlight.
    let leased = lim.refills.do_call(std.text.to_owned(policy.tenant_id), || {
        QuotaStore.lease_tokens(policy.tenant_id, policy.batch_size, now)
    });

    match leased {
        Result.Ok((granted, window_end)) if granted > 0 => {
            lim.cache.with(|mut m| {
                m.insert(
                    std.text.to_owned(policy.tenant_id),
                    LocalQuota { remaining: granted - 1, window_end_ms: window_end },
                );
            });
            true
        }
        _ => false,
    }
}
```

## Deterministic Burst-Bound Verification

Verify under `std.tasks.Tasks.Deterministic` and `std.sys.Clock.Fixed` that 50 concurrent callers sharing a global quota of 12 tokens admit **at most 12** requests—never 13:

```blood
@test
fn edge_limiter_never_exceeds_global_quota(seed: u64) {
    let global_remaining = std.sync.Mutex.new(12 as u64);

    layer MemoryQuotaStore for QuotaStore {
        fn lease_tokens(tenant_id: view str, want: u64, now_ms: u64) -> (u64, u64) fails { str } {
            let take = global_remaining.with(|mut rem| {
                let g = if rem >= want { want } else { rem };
                rem -= g;
                g
            });
            (take, now_ms + 60_000)
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        std.sys.Clock.Fixed(1_000),
        MemoryQuotaStore,
    } {
        let lim = EdgeLimiter {
            cache: std.sync.Mutex.new(Map.new<str, LocalQuota>()),
            refills: std.sync.SingleFlight.new(),
        };
        let policy = TenantPolicy {
            tenant_id: "acme",
            max_per_window: 12,
            window_ms: 60_000,
            batch_size: 4,
        };

        let admitted = std.sync.Mutex.new(0 as u64);
        std.tasks.scope(|s| {
            let i: u64 = 0;
            while i < 50 {
                s.fork(|| {
                    if check_admit(mut lim, policy) {
                        admitted.with(|mut c| c += 1);
                    }
                });
                i += 1;
            }
        });

        std.assert(admitted.into_inner() <= 12);
    }
}
```
