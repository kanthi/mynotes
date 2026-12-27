# Processes, Signals & Worker Supervisors

Long-running daemons need two guarantees: **bounded restarts** when a worker fails, and **graceful shutdown** when the operator or orchestrator sends a termination signal. Structured `scope` + `race` + `std.sys.Clock` gives you deterministic supervision trees you can test without waiting real seconds.

## Bounded Restart Policy

Encode restart limits and exponential backoff as pure data so the supervisor logic can be verified independently of OS timers:

```blood
pub struct RestartPolicy {
    pub max_restarts: u32,
    pub base_backoff_ms: u64,
    pub max_backoff_ms: u64,
}

pub fn compute_backoff_ms(policy: view RestartPolicy, attempt: u32) -> u64 {
    let shift = if attempt > 10 { 10 } else { attempt };
    let delay = policy.base_backoff_ms << (shift as u64);
    if delay > policy.max_backoff_ms {
        policy.max_backoff_ms
    } else {
        delay
    }
}
```

## Structured Supervisor Loop

A supervisor runs a worker function inside a loop, respects a shutdown channel, backs off via `std.sys.Clock`, and stops cleanly once `max_restarts` is exceeded:

```blood
pub enum SupervisorExit {
    ShutdownRequested,
    WorkerCompleted,
    RestartBudgetExhausted(u32),
}

pub fn supervise(
    policy: RestartPolicy,
    worker: fn() -> bool fails { str },
) -> SupervisorExit needs { std.sys.Clock, std.sys.Stdio } {
    let failures: u32 = 0;

    while true {
        match try worker() {
            Result.Ok(true) => return SupervisorExit.WorkerCompleted,
            Result.Ok(false) => return SupervisorExit.ShutdownRequested,
            Result.Err(reason) => {
                failures += 1;
                std.sys.Stdio.eprintln("worker failed ({failures}/{policy.max_restarts}): {reason}");
                if failures >= policy.max_restarts {
                    return SupervisorExit.RestartBudgetExhausted(failures);
                }
                let wait_ms = compute_backoff_ms(policy, failures - 1);
                std.sys.Clock.sleep_ms(wait_ms);
            }
        }
    }
}
```

## Graceful Shutdown with `race`

To stop a group of background workers on shutdown without leaking tasks, race the worker `scope` against a shutdown signal listener:

```blood
pub service ShutdownSignal {
    fn wait_for_stop();
}

pub fn run_daemon() needs { ShutdownSignal, std.sys.Clock, std.sys.Stdio } {
    std.tasks.race(
        || {
            ShutdownSignal.wait_for_stop();
            std.sys.Stdio.println("shutdown signal received; draining workers");
        },
        || {
            std.tasks.scope(|s| {
                s.fork(|| {
                    let _ = supervise(
                        RestartPolicy { max_restarts: 5, base_backoff_ms: 100, max_backoff_ms: 5_000 },
                        || Result.Ok(true),
                    );
                });
            });
        },
    );
}
```

When `ShutdownSignal.wait_for_stop()` completes, `race` cancels the worker `scope`, running every worker's `defer` cleanup blocks before `run_daemon` returns.

## Instant Supervision Tests with `std.sys.Clock.Fixed`

```blood
@test
fn supervisor_exhausts_budget_deterministically() {
    provide { std.sys.Clock.Fixed(0) } {
        let exit = supervise(
            RestartPolicy { max_restarts: 3, base_backoff_ms: 500, max_backoff_ms: 2_000 },
            || fail "simulated crash",
        );
        match exit {
            SupervisorExit.RestartBudgetExhausted(n) => std.assert_eq(n, 3),
            _ => panic("expected RestartBudgetExhausted"),
        }
    }
}
```
