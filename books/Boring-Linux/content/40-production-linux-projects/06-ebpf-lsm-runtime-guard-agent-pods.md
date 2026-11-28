---
title: '06. Project: eBPF + LSM Runtime Guard for AI Agent Pods'
---

# Project: eBPF + LSM Runtime Guard for AI Agent Pods

Write an **eBPF Linux Security Module (LSM)** runtime guard DaemonSet (using **`libbpf`** in C or **`aya`** in Rust) that attaches to **`lsm/bprm_check_security`** and **`lsm/socket_connect`** to block unauthorized `execve` binaries and unexpected outbound network connections from untrusted AI agent containers at the Linux kernel boundary.

## Architecture

```text
AI Agent Pod (untrusted code execution / tool runner)
   ├── execve("/bin/curl")   ──► lsm/bprm_check_security  ──► check allowed cgroup/binary map ──► -EPERM
   └── connect(169.254.169.254:80) ──► lsm/socket_connect  ──► check egress allowlist map   ──► -EACCES
                                                                      │
                                                                      ▼  BPF_MAP_TYPE_RINGBUF
                                                 [ DaemonSet Agent (Rust aya / Go / libbpf) ]
                                                    └── Emit JSON security audit log + Prometheus counter
```

## Prerequisites

- Linux kernel `5.7+` compiled with `CONFIG_BPF_LSM=y` and `lsm=...,bpf` enabled on the kernel boot command line (`/sys/kernel/security/lsm` must include `bpf`).
- BTF enabled (`CONFIG_DEBUG_INFO_BTF=y`, `/sys/kernel/btf/vmlinux` present) for CO-RE (`Compile Once – Run Everywhere`) portability.

## Step 1: Kernel-Space eBPF LSM Program (C / `libbpf`)

Inspect the calling process's `cgroup_id` (mapped by the userspace DaemonSet to Kubernetes pod labels such as `role=ai-agent`) and enforce both execution and metadata-service egress bans directly in kernel space:

```c
// guard.bpf.c
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_endian.h>

#define EPERM 1
#define EACCES 13
#define AF_INET 2

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 4096);
    __type(key, __u64); // guarded cgroup v2 ID
    __type(value, __u8);
} guarded_cgroups SEC(".maps");

struct alert_event {
    __u64 cgroup_id;
    __u32 pid;
    __u32 daddr;
    __u16 dport;
    __u8  kind; // 1 = blocked execve, 2 = blocked egress
    char  comm[16];
};

struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1 << 20);
} events SEC(".maps");

SEC("lsm/socket_connect")
int BPF_PROG(restrict_agent_egress, struct socket *sock, struct sockaddr *address, int addrlen)
{
    __u64 cgid = bpf_get_current_cgroup_id();
    if (!bpf_map_lookup_elem(&guarded_cgroups, &cgid))
        return 0;

    if (address->sa_family != AF_INET)
        return 0;

    struct sockaddr_in *in = (struct sockaddr_in *)address;
    __u32 daddr = bpf_ntohl(in->sin_addr.s_addr);

    // Block cloud metadata endpoint 169.254.169.254 (0xA9FEA9FE)
    if (daddr == 0xA9FEA9FE) {
        struct alert_event *e = bpf_ringbuf_reserve(&events, sizeof(*e), 0);
        if (e) {
            e->cgroup_id = cgid;
            e->pid = bpf_get_current_pid_tgid() >> 32;
            e->daddr = daddr;
            e->dport = bpf_ntohs(in->sin_port);
            e->kind = 2;
            bpf_get_current_comm(&e->comm, sizeof(e->comm));
            bpf_ringbuf_submit(e, 0);
        }
        return -EACCES;
    }
    return 0;
}

SEC("lsm/bprm_check_security")
int BPF_PROG(restrict_agent_exec, struct linux_binprm *bprm)
{
    __u64 cgid = bpf_get_current_cgroup_id();
    if (!bpf_map_lookup_elem(&guarded_cgroups, &cgid))
        return 0;

    // Deny interactive shells or package managers inside guarded agent pods
    char filename[64];
    bpf_probe_read_kernel_str(filename, sizeof(filename), bprm->filename);
    if (__builtin_memcmp(filename, "/bin/sh", 7) == 0 ||
        __builtin_memcmp(filename, "/usr/bin/curl", 13) == 0) {
        return -EPERM;
    }
    return 0;
}

char LICENSE[] SEC("license") = "GPL";
```

## Step 2: DaemonSet Deployment & Cgroup Enrollment

Deploy the loader (in Rust `aya` or Go `cilium/ebpf`) as a Kubernetes `DaemonSet` watching local container cgroups via containerd/CRI socket or `/sys/fs/cgroup` metadata, inserting matching pod `cgroup_id` keys into `guarded_cgroups`:

```yaml
# daemonset.yaml (securityContext excerpt)
securityContext:
  privileged: false
  capabilities:
    add: ["BPF", "PERFMON", "SYS_RESOURCE"]
    drop: ["ALL"]
volumeMounts:
  - name: sys-kernel
    mountPath: /sys/kernel
    readOnly: true
  - name: cgroup
    mountPath: /sys/fs/cgroup
    readOnly: true
```

> [!WARNING]
> Unlike seccomp filters (which lock at process start) or passive tracepoints (which only observe after the fact), `BPF_PROG_TYPE_LSM` enforces synchronous kernel-level allow/deny decisions dynamically per pod cgroup without restarting running pods.

## Acceptance Drills

- Confirm `cat /sys/kernel/security/lsm` lists `bpf` on the worker node and load the DaemonSet.
- Exec into an enrolled AI agent pod (`role=ai-agent`) and verify `curl http://169.254.169.254/latest/meta-data/` and `/bin/sh` fail immediately with `Permission denied` (`-EACCES` / `-EPERM`).
- Inspect the DaemonSet's RingBuf JSON logs and Prometheus counter `agent_lsm_denials_total` to verify each blocked syscall records the exact pod `cgroup_id`, `pid`, and `comm`.
