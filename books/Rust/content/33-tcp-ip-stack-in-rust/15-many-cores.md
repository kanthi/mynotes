---
title: '15. Many Cores'
---

# 15. Many Cores

A single pinned Rust core on `AF_XDP` can saturate a 10 Gbps link, but scaling to 40–100 Gbps across 16 or 32 cores will collapse if all cores contend on one global `Mutex<HashMap<FourTuple, TcpConn>>`. The winning architecture for high-speed networking is **share-nothing thread-per-core** driven by **NIC Receive Side Scaling (RSS)**.

## Symmetric RSS: Pinning every TCP flow to one core

Modern NICs expose multiple hardware RX/TX queue pairs (e.g., 16 queues for 16 CPU cores). On every incoming packet, the NIC hashes the 4-tuple `(src_ip, dst_ip, src_port, dst_port)` using a **Toeplitz hash** and steers the packet to queue `hash % N`.

> [!IMPORTANT]
> **Configure a symmetric Toeplitz RSS key** (e.g., repeating `0x6d, 0x5a`) via `ethtool -X <iface> hkey ...`. With a symmetric key, `hash(A, B, pA, pB) == hash(B, A, pB, pA)`—guaranteeing that both directions of a connection (important for proxies and load balancers) land on the exact same CPU core!

```bash
# Assign 16 combined RX/TX queues and configure a symmetric RSS key
sudo ethtool -L eth0 combined 16
sudo ethtool -X eth0 equal 16
```

## Share-nothing worker topology in Rust

Pin each worker thread to a dedicated physical CPU core (`sched_setaffinity`) on the NIC's local NUMA node. Each core owns:
- Its own `AF_XDP` socket bound strictly to `queue_id = core_id` + its own UMEM pool.
- Its own `!Send` `Rc<RefCell<Stack>>` (TCP table, ARP cache, timer wheel).
- Its own single-threaded async executor and `rginx` worker tasks.

```rust
pub struct CoreConfig {
    pub core_id: usize,
    pub queue_id: u32,
    pub local_mac: [u8; 6],
    pub local_ip: [u8; 4],
}

pub fn spawn_pinned_workers(configs: Vec<CoreConfig>, run_core: fn(CoreConfig)) {
    let mut handles = Vec::with_capacity(configs.len());
    for cfg in configs {
        handles.push(std::thread::spawn(move || {
            pin_current_thread(cfg.core_id);
            run_core(cfg);
        }));
    }
    for h in handles {
        let _ = h.join();
    }
}

#[cfg(target_os = "linux")]
fn pin_current_thread(core_id: usize) {
    // SAFETY: Valid cpu_set_t zero-initialized and populated for a single CPU ID.
    unsafe {
        let mut set: libc::cpu_set_t = std::mem::zeroed();
        libc::CPU_SET(core_id, &mut set);
        libc::sched_setaffinity(0, std::mem::size_of::<libc::cpu_set_t>(), &set);
    }
}

#[cfg(not(target_os = "linux"))]
fn pin_current_thread(_core_id: usize) {}
```

Because **zero TCP state crosses cores**, L1/L2 caches stay hot, cache-line bouncing disappears, and throughput scales nearly linearly with core count.

## Reference materials

- [Linux Kernel Documentation — AF_XDP](https://docs.kernel.org/networking/af_xdp.html)
- [Understanding the processor and cache lines](../25-rust-atomics-and-locks/07-understanding-the-processor.md)
- [Profiling and zero-copy systems](../30-observability-and-sre/02-profiling-zero-copy-and-deployment.md)
