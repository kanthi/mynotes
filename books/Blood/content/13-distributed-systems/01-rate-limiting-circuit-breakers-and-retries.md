# Rate Limiting, Circuit Breakers & Retries

Resilient distributed services combine **rate limiting** (to shed excess load before saturation) with **circuit breakers** (to stop hammering an already unhealthy dependency). Both depend on time—which means declaring `needs { std.sys.Clock }` lets you test every edge case deterministically with `std.sys.Clock.Fixed`.

## Token-Bucket Rate Limiter

A token bucket refills at a fixed rate per second up to `capacity`. By reading timestamps from `std.sys.Clock.now_ms()`, tests can jump forward in time instantaneously:

```blood
pub struct TokenBucket {
    pub capacity: u64,
    pub refill_per_sec: u64,
    pub tokens: u64,
    pub last_refill_ms: u64,
}

pub fn new_bucket(capacity: u64, refill_per_sec: u64) -> TokenBucket needs { std.sys.Clock } {
    TokenBucket {
        capacity,
        refill_per_sec,
        tokens: capacity,
        last_refill_ms: std.sys.Clock.now_ms(),
    }
}

pub fn allow_request(mut b: TokenBucket, cost: u64) -> bool needs { std.sys.Clock } {
    let now = std.sys.Clock.now_ms();
    if now > b.last_refill_ms {
        let elapsed_ms = now - b.last_refill_ms;
        let added = (elapsed_ms * b.refill_per_sec) / 1_000;
        if added > 0 {
            let next = b.tokens + added;
            b.tokens = if next > b.capacity { b.capacity } else { next };
            b.last_refill_ms = now;
        }
    }
    if b.tokens >= cost {
        b.tokens -= cost;
        true
    } else {
        false
    }
}
```

## Circuit Breaker State Machine

A circuit breaker transitions between `Closed`, `Open(opened_at_ms)`, and `HalfOpen`:

```blood
pub enum BreakerState {
    Closed,
    Open(u64),
    HalfOpen,
}

pub struct CircuitBreaker {
    pub state: BreakerState,
    pub consecutive_failures: u32,
    pub failure_threshold: u32,
    pub cooldown_ms: u64,
}

pub fn can_attempt(mut cb: CircuitBreaker) -> bool needs { std.sys.Clock } {
    let now = std.sys.Clock.now_ms();
    match cb.state {
        BreakerState.Closed => true,
        BreakerState.HalfOpen => true,
        BreakerState.Open(opened_at) => {
            if now >= opened_at + cb.cooldown_ms {
                cb.state = BreakerState.HalfOpen;
                true
            } else {
                false
            }
        }
    }
}

pub fn record_success(mut cb: CircuitBreaker) {
    cb.consecutive_failures = 0;
    cb.state = BreakerState.Closed;
}

pub fn record_failure(mut cb: CircuitBreaker) needs { std.sys.Clock } {
    cb.consecutive_failures += 1;
    match cb.state {
        BreakerState.HalfOpen => {
            cb.state = BreakerState.Open(std.sys.Clock.now_ms());
        }
        BreakerState.Closed => {
            if cb.consecutive_failures >= cb.failure_threshold {
                cb.state = BreakerState.Open(std.sys.Clock.now_ms());
            }
        }
        BreakerState.Open(_) => {}
    }
}
```

## Deterministic Time-Advance Test

```blood
@test
fn circuit_breaker_opens_and_recovers_after_cooldown() {
    let clock = std.sys.Clock.Fixed(1_000);
    provide { clock } {
        let cb = CircuitBreaker {
            state: BreakerState.Closed,
            consecutive_failures: 0,
            failure_threshold: 2,
            cooldown_ms: 5_000,
        };

        record_failure(mut cb);
        std.assert(can_attempt(mut cb));
        record_failure(mut cb);
        // Threshold reached -> Open
        std.assert(!can_attempt(mut cb));

        // Advance virtual clock past cooldown -> HalfOpen
        clock.advance_ms(5_000);
        std.assert(can_attempt(mut cb));

        // Probe succeeds -> Closed
        record_success(mut cb);
        std.assert_eq(cb.consecutive_failures, 0);
    }
}
```
