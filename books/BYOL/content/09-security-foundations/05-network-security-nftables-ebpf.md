---
title: 'Network Security: nftables and eBPF'
---

# Network Security: nftables and eBPF

A Linux distribution's default network security layer sits on two complementary kernel subsystems: `nftables` for stateful packet filtering, NAT, and policy enforcement inside Netfilter, and eBPF (`XDP`, `tcx`, and `cgroup` socket hooks) for high-speed programmable packet processing and identity-aware enforcement. Modern distributions no longer ship `iptables` as their native firewall backend; `iptables-nft` exists only as a translation shim over the `nf_tables` Netfilter API.

## Netfilter Hook Architecture and Why nftables Replaced iptables

Every packet traversing the Linux network stack passes through a fixed sequence of Netfilter hooks, each identified by its attachment point in the protocol stack:

```text
  NIC Driver (RX)
       │
       ▼  [XDP hook: before sk_buff allocation]
  netif_receive_skb
       │
       ▼  [tcx / ingress netdev hook]
  NF_INET_PRE_ROUTING ──► Routing Decision
                               │
                 ┌─────────────┴─────────────┐
                 ▼ (local delivery)          ▼ (forwarded)
          NF_INET_LOCAL_IN            NF_INET_FORWARD
                 │                           │
                 ▼                           │
          Local Socket / Process             │
                 │                           │
                 ▼                           │
          NF_INET_LOCAL_OUT                  │
                 │                           │
                 └─────────────┬─────────────┘
                               ▼
                      NF_INET_POST_ROUTING
                               │
                               ▼  [tcx / egress netdev hook]
                        NIC Driver (TX)
```

Legacy `iptables` (using `x_tables`) suffered from three structural limitations that `nftables` eliminates:

- **Linear rule evaluation vs. register-based bytecode**: `iptables` evaluated rules sequentially in kernel space. Adding 10,000 blocked IP addresses meant 10,000 linear comparisons per packet unless administrators bolted on `ipset`. `nftables` compiles rules into compact bytecode for an in-kernel virtual machine (`nf_tables`) and treats sets, maps, and concatenations as first-class primitives backed by hash tables, red-black trees, and bitmap/pipapo structures.
- **Separate tools for each protocol family**: `iptables`, `ip6tables`, `arptables`, and `ebtables` duplicated rulesets and conntrack logic. `nftables` unifies IPv4 and IPv6 under the `inet` address family.
- **Non-atomic updates**: `iptables-restore` had to lock, serialize, and replace entire tables per family. `nftables` executes every change inside a single Netlink transaction (`NFNL_MSG_BATCH_BEGIN` / `NFNL_MSG_BATCH_END`), guaranteeing zero packet-drop windows during reloads.

> [!NOTE]
> Verify that your distribution kernel enables `CONFIG_NF_TABLES`, `CONFIG_NF_TABLES_INET`, `CONFIG_NFT_CT`, `CONFIG_NFT_REJECT`, `CONFIG_NFT_FIB_INET`, and `CONFIG_NF_FLOW_TABLE` as built-in (`=y`) or loadable modules (`=m`). Without `CONFIG_NFT_FIB_INET`, reverse-path filtering (`fib saddr . iif oif`) in `inet` tables fails to load.

## Designing a Production `inet` Ruleset with nftables

A distribution's baseline `/etc/nftables.conf` should use the `inet` family so a single policy governs both IPv4 and IPv6. Unlike `iptables`, `nftables` has no built-in default chains; you define only the hooks you need, and packets not matching any registered hook pass unimpeded.

```nftables
#!/usr/sbin/nft -f

flush ruleset

table inet filter {
    # Dynamic set for rate-limited SSH offenders (auto-expires after 15 minutes)
    set ssh_ratelimit_v4 {
        type ipv4_addr
        size 65536
        flags dynamic,timeout
        timeout 15m
    }

    set ssh_ratelimit_v6 {
        type ipv6_addr
        size 65536
        flags dynamic,timeout
        timeout 15m
    }

    # Static set of allowed management CIDRs
    set admin_nets_v4 {
        type ipv4_addr
        flags interval
        elements = { 10.20.0.0/16, 192.168.50.0/24 }
    }

    chain input {
        type filter hook input priority filter; policy drop;

        # 1. Fast path: accept established/related, drop invalid conntrack state
        ct state vmap { established : accept, related : accept, invalid : drop }

        # 2. Loopback traffic
        iifname "lo" accept

        # 3. Essential ICMPv6 (Neighbor Discovery & Path MTU) and ICMPv4
        # Never drop ICMPv6 types 133-136; doing so breaks IPv6 address resolution.
        ip6 nexthdr icmpv6 icmpv6 type {
            destination-unreachable, packet-too-big, time-exceeded,
            parameter-problem, echo-request, echo-reply,
            nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert
        } limit rate 100/second accept

        ip protocol icmp icmp type {
            destination-unreachable, time-exceeded,
            parameter-problem, echo-request, echo-reply
        } limit rate 100/second accept

        # 4. SSH with per-source rate limiting
        tcp dport 22 ct state new add @ssh_ratelimit_v4 { ip saddr limit rate over 6/minute burst 3 packets } drop
        tcp dport 22 ct state new add @ssh_ratelimit_v6 { ip6 saddr limit rate over 6/minute burst 3 packets } drop
        tcp dport 22 ct state new ip saddr @admin_nets_v4 accept

        # 5. HTTP/HTTPS service exposure
        tcp dport { 80, 443 } ct state new accept

        # 6. Explicit rejection with rate-limited logging for diagnostics
        limit rate 5/minute log prefix "nft-input-drop: " flags all
        meta l4proto tcp reject with tcp reset
        reject with icmpx type port-unreachable
    }

    chain forward {
        type filter hook forward priority filter; policy drop;
    }

    chain output {
        type filter hook output priority filter; policy accept;
    }
}
```

### Atomic Validation and Reloads

Never apply an `nftables` configuration without syntax-checking it first. Because `flush ruleset` and the subsequent `table` definitions live in the same file, `nft -f` wraps the entire file in a single Netlink batch:

```bash
# Dry-run syntax and kernel-capability check without altering active rules
nft -c -f /etc/nftables.conf

# Apply atomically (old ruleset stays active until the new batch commits)
nft -f /etc/nftables.conf

# Inspect active ruleset with kernel handles (needed for targeted rule deletion)
nft -a list ruleset
```

### Accelerating Forwarded Traffic with Flowtables

For router, gateway, or container-host distributions, `nftables` flowtables bypass the full `forward` chain and conntrack lookup for established flows, offloading them directly after the `ingress` hook:

```nftables
table inet router {
    flowtable f {
        hook ingress priority 0
        devices = { eth0, eth1 }
    }

    chain forward {
        type filter hook forward priority filter; policy drop;
        ip protocol { tcp, udp } flow add @f
        ct state established,related accept
        iifname "eth1" oifname "eth0" accept
    }
}
```

## eBPF Networking: XDP, `tcx`, and `cgroup` Hooks

While `nftables` excels at stateful L3/L4 policy, every packet it inspects has already incurred the cost of allocating an `sk_buff` metadata structure and traversing the network driver's NAPI poll loop. eBPF lets a distribution attach verified, JIT-compiled programs directly to lower-level hooks.

| Hook | Execution Point | `sk_buff` Allocated? | Primary Security Use Case |
| :--- | :--- | :--- | :--- |
| **XDP (`BPF_PROG_TYPE_XDP`)** | NIC RX ring buffer (driver) | No (`xdp_buff`) | Line-rate DDoS mitigation, SYN/UDP flood drop, L4 load balancing |
| **`tcx` (`BPF_PROG_TYPE_SCHED_CLS`)** | Traffic control ingress/egress | Yes (`__sk_buff`) | Container CNI enforcement, packet mangling, egress filtering |
| **`cgroup/inet` (`BPF_CGROUP_INET_*`)** | Socket `connect`/`bind`/TX/RX | Yes / Socket | Per-systemd-unit or per-pod egress policy without IP rules |
| **LSM (`BPF_PROG_TYPE_LSM`)** | Kernel security hooks | N/A | Socket creation and `bind()` MAC policy |

### Writing and Attaching a Minimal XDP Drop Program

Modern eBPF development (Linux 6.6+ with `libbpf` and BTF CO-RE) compiles C directly against a kernel-generated `vmlinux.h` header, eliminating kernel-header version mismatches across distribution builds.

Generate `vmlinux.h` from the running or target kernel's BTF:

```bash
bpftool btf dump file /sys/kernel/btf/vmlinux format c > vmlinux.h
```

Below is a self-contained XDP program (`xdp_drop_port.c`) that drops incoming UDP packets destined for port `1900` (SSDP amplification traffic) at the NIC driver before `sk_buff` allocation, while counting dropped packets in a per-CPU array map:

```c
// xdp_drop_port.c
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>

#define ETH_P_IP 0x0800
#define IPPROTO_UDP 17
#define DROP_PORT 1900

struct {
    __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u64);
} drop_cnt SEC(".maps");

SEC("xdp")
int xdp_ssdp_filter(struct xdp_md *ctx) {
    void *data     = (void *)(long)ctx->data;
    void *data_end = (void *)(long)ctx->data_end;

    struct ethhdr *eth = data;
    if ((void *)(eth + 1) > data_end)
        return XDP_PASS;

    if (eth->h_proto != bpf_htons(ETH_P_IP))
        return XDP_PASS;

    struct iphdr *ip = (void *)(eth + 1);
    if ((void *)(ip + 1) > data_end)
        return XDP_PASS;

    // Validate variable IPv4 header length (ihl * 4 bytes)
    if (ip->ihl < 5)
        return XDP_PASS;
    void *l4 = (void *)ip + (ip->ihl * 4);

    if (ip->protocol != IPPROTO_UDP)
        return XDP_PASS;

    struct udphdr *udp = l4;
    if ((void *)(udp + 1) > data_end)
        return XDP_PASS;

    if (udp->dest == bpf_htons(DROP_PORT)) {
        __u32 key = 0;
        __u64 *cnt = bpf_map_lookup_elem(&drop_cnt, &key);
        if (cnt)
            (*cnt)++;
        return XDP_DROP;
    }

    return XDP_PASS;
}

char _license[] SEC("license") = "GPL";
```

Compile, load, and attach the program using `clang` and `bpftool`:

```bash
# Compile with BTF debug info (-g) and optimization (-O2 required by the eBPF verifier)
clang -O2 -g -target bpf -D__TARGET_ARCH_x86 -c xdp_drop_port.c -o xdp_drop_port.o

# Load and pin the program and its maps under /sys/fs/bpf
bpftool prog load xdp_drop_port.o /sys/fs/bpf/xdp_ssdp pinmaps /sys/fs/bpf/xdp_ssdp_maps

# Attach to eth0 in native driver mode (falls back to generic skb mode if driver lacks XDP)
bpftool net attach xdp pinned /sys/fs/bpf/xdp_ssdp dev eth0

# Inspect the drop counter map
bpftool map dump pinned /sys/fs/bpf/xdp_ssdp_maps/drop_cnt
```

> [!IMPORTANT]
> The in-kernel eBPF verifier rejects any program that reads packet memory without an explicit bounds check (`(void *)(hdr + 1) > data_end`) before every pointer dereference, or any program compiled without `-O2` (unoptimized `-O0` generates stack spills the verifier cannot track).

### Attaching to `tcx` and `cgroup` Hooks

Since Linux 6.6, `tcx` replaces legacy `qdisc clsact` netlink attachment with `bpf_link`-based ordering, preventing different daemons (such as a distribution firewall and a container CNI) from overwriting each other's ingress/egress filters:

```bash
# Inspect attached XDP and tcx programs on all interfaces
bpftool net list
```

For per-service sandboxing, `systemd` integrates directly with `BPF_CGROUP_INET_INGRESS` and `BPF_CGROUP_INET_EGRESS` via `IPAddressAllow=` and `IPAddressDeny=` unit directives, compiling an eBPF IP-prefix trie per unit cgroup without touching the host's `nftables` ruleset.

## Production Failure Modes

- **Table ownership collisions (`flush ruleset` vs. container runtimes)**: Running `flush ruleset` in `/etc/nftables.conf` wipes out tables managed by `dockerd`, `podman`/`netavark`, `libvirt`, or `firewalld`. In production, either scope your distribution's base firewall to `delete table inet filter` before recreating `table inet filter`, or use `nftables` `include` directories where each subsystem owns a named table.
- **Conntrack table exhaustion (`nf_conntrack: table full, dropping packet`)**: Stateful `ct state` rules allocate an entry in `/proc/sys/net/netfilter/nf_conntrack_count` for every flow. Under a SYN flood, `nf_conntrack_max` fills up and legitimate connections drop. Mitigate this by dropping floods in XDP before conntrack runs, enabling `net.ipv4.tcp_syncookies = 1`, or marking stateless high-volume UDP/transit flows with `notrack` in a `raw` (`priority -300`) `prerouting` chain.
- **Silent drops in `tcpdump` under XDP**: Because `XDP_DROP` discards packets inside the NIC driver before `sk_buff` creation, `AF_PACKET` (`tcpdump`, `wireshark`) never sees dropped packets. Always maintain an eBPF counter map or ring-buffer event stream (`BPF_MAP_TYPE_RINGBUF`) for observability; see [Troubleshooting: Security Issues](07-troubleshooting-security-issues.md) for debugging techniques.
- **Generic XDP (`xdpgeneric`) performance cliff**: If a NIC driver lacks native XDP support, attaching in generic mode runs the XDP program *after* `sk_buff` allocation, negating the zero-allocation speedup. Verify attachment mode with `bpftool net list` (`driver` vs `generic`).
