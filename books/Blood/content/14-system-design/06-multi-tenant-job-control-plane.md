# Multi-Tenant Job Control Plane

A multi-tenant job scheduler must prevent one noisy tenant from starving others, route jobs deterministically to worker shards, and automatically reassign work when a worker misses its heartbeat lease.

## Control-Plane State & Fair Tenant Quotas

Each tenant has an active-job cap (`max_in_flight`), and every leased job carries a `lease_expires_ms` timestamp driven by `std.sys.Clock`:

```blood
pub enum JobState {
    Queued,
    Leased(str, u64), // (worker_id, lease_expires_ms)
    Done,
}

pub struct ManagedJob {
    pub id: u64,
    pub tenant: str,
    pub state: JobState,
}

pub struct ControlPlane {
    pub jobs: Vec<ManagedJob>,
    pub tenant_limit: u64,
    pub lease_ttl_ms: u64,
}

fn active_for_tenant(cp: view ControlPlane, tenant: view str) -> u64 {
    let count: u64 = 0;
    for j in cp.jobs {
        if j.tenant == tenant {
            match j.state {
                JobState.Leased(_, _) => count += 1,
                _ => {}
            }
        }
    }
    count
}

pub fn reclaim_expired_leases(mut cp: ControlPlane) -> u64 needs { std.sys.Clock } {
    let now = std.sys.Clock.now_ms();
    let reclaimed: u64 = 0;
    let i: u64 = 0;
    while i < cp.jobs.len() {
        let expired = match cp.jobs.get_view(i).state {
            JobState.Leased(_, exp) => now >= exp,
            _ => false,
        };
        if expired {
            cp.jobs.get_mut(i).state = JobState.Queued;
            reclaimed += 1;
        }
        i += 1;
    }
    reclaimed
}

pub fn claim_next(mut cp: ControlPlane, worker_id: view str) -> Option<u64> needs { std.sys.Clock } {
    let _ = reclaim_expired_leases(mut cp);
    let now = std.sys.Clock.now_ms();

    let i: u64 = 0;
    while i < cp.jobs.len() {
        let is_queued = match cp.jobs.get_view(i).state {
            JobState.Queued => true,
            _ => false,
        };
        if is_queued {
            let tenant = cp.jobs.get_view(i).tenant;
            if active_for_tenant(cp, tenant) < cp.tenant_limit {
                let job_id = cp.jobs.get_view(i).id;
                cp.jobs.get_mut(i).state = JobState.Leased(
                    std.text.to_owned(worker_id),
                    now + cp.lease_ttl_ms,
                );
                return Option.Some(job_id);
            }
        }
        i += 1;
    }
    Option.None
}
```

## Simulating Noisy Tenants & Worker Crashes

Using `std.sys.Clock.Fixed`, prove two key properties in milliseconds:
1. **Fairness**: When Tenant A hits `tenant_limit`, Worker 2 immediately skips Tenant A's queued backlog and picks up Tenant B's job.
2. **Failover**: If Worker 1 dies without completing its job, advancing the virtual clock past `lease_ttl_ms` reclaims the lease so Worker 2 finishes it.

```blood
@test
fn control_plane_enforces_tenant_fairness_and_lease_failover() {
    let clock = std.sys.Clock.Fixed(1_000);
    provide { clock } {
        let cp = ControlPlane {
            jobs: [
                ManagedJob { id: 1, tenant: "noisy", state: JobState.Queued },
                ManagedJob { id: 2, tenant: "noisy", state: JobState.Queued },
                ManagedJob { id: 3, tenant: "quiet", state: JobState.Queued },
            ],
            tenant_limit: 1,
            lease_ttl_ms: 5_000,
        };

        // Worker 1 claims noisy job #1
        std.assert_eq(claim_next(mut cp, "worker-1"), Option.Some(1));

        // Worker 2 skips noisy job #2 (limit=1 reached) and serves quiet job #3
        std.assert_eq(claim_next(mut cp, "worker-2"), Option.Some(3));

        // Worker 1 crashes; advance clock past lease TTL -> job #1 reclaimed
        clock.advance_ms(5_000);
        std.assert_eq(claim_next(mut cp, "worker-2"), Option.Some(1));
    }
}
```
