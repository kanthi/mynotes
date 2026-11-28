---
title: '10. Project: XDP / AF_XDP L4 Packet Filter & Load Balancer'
---

# Project: XDP / AF_XDP L4 Packet Filter & Load Balancer

Build a high-throughput **XDP + `AF_XDP` Layer-4 packet filter and load balancer** that validates Ethernet/IPv4/TCP/UDP bounds inside the NIC driver (`XDP_DROP` malformed or blocked packets before `sk_buff` allocation), redirects valid target flows into userspace **`AF_XDP` UMEM rings** via `XSKMAP`, and measures CPU/cache bottlenecks using **`perf`** and **`bpftool`**.

## Dataplane Flow

```text
NIC RX Queue (DMA)
        │
        ▼  Native XDP Hook (xdp_buff)
[ eBPF XDP Filter & Classifier ]
   ├── Malformed / truncated header / blocklisted CIDR  ──► XDP_DROP (per-CPU counter++)
   ├── Control plane (SSH / BGP / ARP)                  ──► XDP_PASS (normal Linux sk_buff)
   └── Target VIP flow (5-tuple hash)                   ──► XDP_REDIRECT -> XSKMAP (AF_XDP queue)
                                                               │
                                                               ▼  Zero-Copy UMEM Ring
                                                    [ Userspace L4 LB / Forwarder ]
```

## Step 1: Driver-Level L3/L4 Header Validation & `XSKMAP` Redirect

Keep per-CPU drop and redirect counters in `BPF_MAP_TYPE_PERCPU_ARRAY` to eliminate cross-core atomic lock contention at multi-Mpps rates:

```c
// xdp_l4_lb.bpf.c
#include <linux/bpf.h>
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/tcp.h>
#include <linux/in.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>

struct {
    __uint(type, BPF_MAP_TYPE_XSKMAP);
    __uint(max_entries, 64);
    __type(key, __u32);
    __type(value, __u32);
} xsks_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
    __uint(max_entries, 4);
    __type(key, __u32);
    __type(value, __u64);
} stats_map SEC(".maps"); // 0=pass, 1=drop_malformed, 2=redirect_xsk

static __always_inline void bump_stat(__u32 idx) {
    __u64 *cnt = bpf_map_lookup_elem(&stats_map, &idx);
    if (cnt)
        (*cnt)++;
}

SEC("xdp")
int xdp_l4_filter(struct xdp_md *ctx)
{
    void *data     = (void *)(long)ctx->data;
    void *data_end = (void *)(long)ctx->data_end;

    struct ethhdr *eth = data;
    if ((void *)(eth + 1) > data_end) {
        bump_stat(1);
        return XDP_DROP;
    }

    if (eth->h_proto != bpf_htons(ETH_P_IP)) {
        bump_stat(0);
        return XDP_PASS;
    }

    struct iphdr *ip = (void *)(eth + 1);
    if ((void *)(ip + 1) > data_end || ip->ihl < 5) {
        bump_stat(1);
        return XDP_DROP;
    }

    // Validate TCP header bounds and drop invalid SYN+FIN Christmas-tree packets
    if (ip->protocol == IPPROTO_TCP) {
        struct tcphdr *tcp = (void *)ip + (ip->ihl * 4);
        if ((void *)(tcp + 1) > data_end) {
            bump_stat(1);
            return XDP_DROP;
        }
        if (tcp->syn && tcp->fin) {
            bump_stat(1);
            return XDP_DROP;
        }
        if (tcp->dest == bpf_htons(8080)) {
            __u32 qid = ctx->rx_queue_index;
            if (bpf_map_lookup_elem(&xsks_map, &qid)) {
                bump_stat(2);
                return bpf_redirect_map(&xsks_map, qid, XDP_PASS);
            }
        }
    }

    bump_stat(0);
    return XDP_PASS;
}

char _license[] SEC("license") = "GPL";
```

## Step 2: Userspace `AF_XDP` UMEM Ring & Consistent Hashing

In userspace (using `libxdp` in C, `aya`/`xsk-rs` in Rust, or `asavie/xdp` in Go):
1. Allocate page-aligned UMEM (`posix_memalign`) divided into 2 KiB or 4 KiB frames and register `FILL`, `COMPLETION`, `RX`, and `TX` rings.
2. Bind the `AF_XDP` socket to the interface queue ID `rx_queue_index` and insert the socket FD into `xsks_map[qid]`.
3. Poll `RX` descriptors, hash the 5-tuple `(src_ip, dst_ip, src_port, dst_port, proto)` using FNV-1a or Maglev lookup to select a backend, rewrite the L2/L3 destination + checksums in place, and submit frames to the `TX` ring in batches.

## Step 3: Profiling with `perf` and `bpftool`

Measure packet throughput, cache misses, and XDP JIT instruction cycles under synthetic traffic (`pktgen` or `trex` across a `veth` pair):

```bash
# Profile XDP + AF_XDP worker CPU hot spots and L1/LLC cache misses
sudo perf record -F 999 -a -g -- sleep 15
sudo perf report --stdio --sort comm,dso,symbol | head -n 30

# Inspect per-CPU XDP counters and JIT-compiled bytecode stats
sudo bpftool prog dump jited name xdp_l4_filter | head -n 30
sudo bpftool map dump name stats_map
```

> [!TIP]
> Pin each `AF_XDP` worker thread to the exact NUMA core servicing its NIC RX queue IRQ (`ethtool -L` / `/proc/irq/*/smp_affinity_list`) so zero-copy UMEM pages never bounce across CPU L1/L2 caches.

## Acceptance Drills

- Replay malformed `SYN+FIN` TCP frames and truncated packets with `scapy` over a `veth` namespace link and verify `stats_map[1]` increments while `tcpdump` sees zero leaked malformed frames.
- Send valid HTTP/TCP traffic on port `8080`, verify `XDP_REDIRECT` forwards frames through `xsks_map` to the userspace `AF_XDP` load balancer, and compare `perf stat -e cache-misses,cycles` before and after batching `TX` ring submissions.
