---
title: 'Project: Rust Wasm Scheduler with Wasmtime, Tokio Proxy & Cgroups'
---

# Project: Rust Wasm Scheduler with Wasmtime, Tokio Proxy & Cgroups

Schedule untrusted, multi-tenant **WebAssembly (WASI)** workers using **`wasmtime`** behind an async **`tokio` / `axum` HTTP proxy**, enforcing memory/CPU limits via **Wasmtime resource limiters + Linux `cgroup v2` slices** (or **Firecracker / Linux namespaces** for stronger multi-tenant isolation).

## Architecture

```text
Incoming HTTP Request (/fn/{tenant_id})
        │
        ▼
[ Tokio + Axum Reverse Proxy ]
   ├── Lookup/compile Wasm module cache (wasmtime::Engine + precompiled .cwasm)
   ├── Enforce Fuel / Epoch interruption (CPU time cap) + StoreLimits (linear memory cap)
   └── Dispatch to Worker Pool / Isolated Linux Namespace + cgroup v2 (memory.max, cpu.max)
```

## Step 1: Bounded `wasmtime` Execution with `StoreLimits` and Epoch Interruption

Never run untrusted Wasm modules without bounding both **heap growth** (`StoreLimitsBuilder`) and **infinite loops** (epoch-based preemption on a background Tokio timer):

```rust
use std::sync::Arc;
use std::time::Duration;
use wasmtime::{Config, Engine, Module, Store, StoreLimits, StoreLimitsBuilder};

pub struct SandboxState {
    limits: StoreLimits,
}

pub fn build_engine() -> anyhow::Result<Engine> {
    let mut cfg = Config::new();
    cfg.epoch_interruption(true);
    cfg.async_support(true);
    let engine = Engine::new(&cfg)?;

    // Background ticker increments the engine epoch every 10ms to preempt runaway guests
    let ticker_engine = engine.clone();
    tokio::spawn(async move {
        let mut interval = tokio::time::interval(Duration::from_millis(10));
        loop {
            interval.tick().await;
            ticker_engine.increment_epoch();
        }
    });

    Ok(engine)
}

pub async fn run_bounded_worker(
    engine: &Engine,
    module: &Module,
    max_mem_bytes: usize,
    max_ticks: u64,
) -> anyhow::Result<()> {
    let limits = StoreLimitsBuilder::new()
        .memory_size(max_mem_bytes)
        .instances(4)
        .build();

    let mut store = Store::new(engine, SandboxState { limits });
    store.limiter(|state| &mut state.limits);
    store.set_epoch_deadline(max_ticks);

    let instance = wasmtime::Instance::new_async(&mut store, module, &[]).await?;
    let func = instance.get_typed_func::<(), ()>(&mut store, "_start")?;
    func.call_async(&mut store, ()).await?;
    Ok(())
}
```

## Step 2: Enforcing Linux `cgroup v2` & Namespace Boundaries

For OS-level isolation around each worker shard (protecting against host file-descriptor, PID, and network-egress leaks beyond WASI capabilities):
- Spawn worker runner processes inside unprivileged `CLONE_NEWUSER | CLONE_NEWPID | CLONE_NEWNET | CLONE_NEWNS` namespaces (or inside a lightweight Firecracker microVM pool for untrusted multi-tenant code).
- Place each worker PID into a dedicated `cgroup v2` directory (`/sys/fs/cgroup/wasm-workers/<tenant>/`) with explicit CPU and memory caps:

```bash
# Provision a cgroup v2 worker slice: 256 MiB hard RAM limit, 50% of 1 CPU core
mkdir -p /sys/fs/cgroup/wasm-workers/tenant-a
echo $((256 * 1024 * 1024)) > /sys/fs/cgroup/wasm-workers/tenant-a/memory.max
echo "50000 100000" > /sys/fs/cgroup/wasm-workers/tenant-a/cpu.max
```

> [!IMPORTANT]
> Pre-compile `.wasm` modules once into `.cwasm` artifacts (`Engine::precompile_module`) keyed by SHA-256 digest; cold-start instantiation then drops from tens of milliseconds of Cranelift JIT compilation to sub-millisecond `mmap` loading.

## Acceptance Drills

- Execute an infinite-loop Wasm module (`loop {}`) through the Tokio proxy and verify epoch interruption aborts execution within `max_ticks * 10ms` and returns HTTP `504` without starving other concurrent tenants.
- Execute a Wasm module attempting to allocate `512 MiB` inside a `64 MiB` `StoreLimits` + `cgroup v2` cap and verify clean trap termination.
- Benchmark 500 concurrent requests against pre-compiled `.cwasm` workers with `oha` or `wrk` and measure p99 cold-start vs warm-pool latency.
