---
title: '14. AF_XDP'
---

# 14. AF_XDP

Our Linux TAP lab is great for correctness, but TAP copies every frame across the kernel/userspace boundary with `read()`/`write()` syscalls—capping throughput around ~200–400 kpps. To reach **10+ Mpps** per core without taking the entire NIC away from Linux (as DPDK does), we swap our `Device` backend to **Linux `AF_XDP`** ([Linux Kernel AF_XDP Documentation](https://docs.kernel.org/networking/af_xdp.html)).

![AF_XDP zero-copy UMEM ring architecture (Fill, RX, TX, Completion rings) paired with NIC RSS symmetric Toeplitz hashing to pinned share-nothing Rust cores](../../images/diagram-rust-tcpip-afxdp-multicore.svg)

## UMEM and the four lock-free SPSC rings

An `AF_XDP` socket (`XSK`) maps a single contiguous `mmap`'d memory region (**UMEM**, e.g., 4,096 × 2,048-byte frames = 8 MB) shared directly between your Rust process and the NIC's DMA engine. Ownership of each frame passes back and forth through **four Single-Producer Single-Consumer (SPSC) rings** using acquire/release atomics:

| Ring | Direction | Purpose |
|------|-----------|---------|
| **FILL** | Userspace -> Kernel/NIC | Hand empty UMEM frame addresses to the NIC so it can DMA incoming packets |
| **RX** | Kernel/NIC -> Userspace | Receive `(addr, len)` descriptors for arrived Ethernet frames |
| **TX** | Userspace -> Kernel/NIC | Submit `(addr, len)` descriptors for outbound Ethernet frames |
| **COMPLETION** | Kernel/NIC -> Userspace | Reclaim UMEM frame addresses once the NIC finishes transmitting them |

An tiny **eBPF XDP program** attached to the NIC inspects incoming frames at driver-RX time—before `sk_buff` allocation—and calls `bpf_redirect_map(&xsks_map, ctx->rx_queue_index, 0)` for traffic targeting your stack's IP/port, while returning `XDP_PASS` so SSH and management traffic still flow normally to the Linux kernel!

## Zero-copy frame lifecycle in Rust

```rust
/// A single UMEM frame handle (index into the mmap'd 2048-byte chunk pool).
#[derive(Debug, Clone, Copy)]
pub struct FrameAddr(pub u64);

pub struct FramePool {
    free: Vec<FrameAddr>,
}

impl FramePool {
    pub fn new(num_frames: usize, frame_size: u64) -> Self {
        let free = (0..num_frames as u64).map(|i| FrameAddr(i * frame_size)).collect();
        Self { free }
    }

    #[inline]
    pub fn alloc(&mut self) -> Option<FrameAddr> { self.free.pop() }

    #[inline]
    pub fn free(&mut self, addr: FrameAddr) { self.free.push(addr); }
}
```

### Zero-copy TX & `XDP_USE_NEED_WAKEUP`

Always bind with `XDP_USE_NEED_WAKEUP` so your poll loop only issues a `sendto(..., MSG_DONTWAIT)` or `poll()` syscall when the kernel sets the `XDP_RING_NEED_WAKEUP` flag—meaning under heavy load, your Rust stack processes **millions of packets per second with zero syscalls**! On supported NICs, enable [AF_XDP TX metadata](https://docs.kernel.org/networking/xsk-tx-metadata.html) to offload IPv4/TCP checksum calculation to hardware.

## Reference materials

- [Linux Kernel Documentation — AF_XDP](https://docs.kernel.org/networking/af_xdp.html)
- [Linux Kernel Documentation — AF_XDP TX Metadata](https://docs.kernel.org/networking/xsk-tx-metadata.html)
- [Memory ordering and acquire/release atomics](../25-rust-atomics-and-locks/03-memory-ordering.md)
