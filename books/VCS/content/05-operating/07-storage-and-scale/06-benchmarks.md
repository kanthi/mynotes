---
title: Benchmarks
---

# Benchmarks

Standard infrastructure benchmarks (`dd`, sequential `fio`, or single-connection `iperf3`) routinely mispredict Git server performance. A Git hosting node does not behave like a video streaming server or a pure OLTP database: a single `git clone` interleaves random 4 KB metadata lookups (loose objects, `packed-refs`, `.idx` fanout tables), memory-mapped bitmap operations, CPU-bound zlib decompression/recompression, and multi-megabyte sequential packfile writes. Benchmarking Git requires measuring realistic protocol concurrency, repository shapes, and cache states.

## Metrics That Actually Predict Production Health

Measure these four dimensions rather than raw disk MB/s:

1. **Negotiation Latency (TTFB)**: Time from TCP/SSH connect to the first byte of packfile data (`ls-refs` + `want`/`have` walk). Driven by ref count, `commit-graph` presence, and `packed-refs` vs `reftable` format.
2. **Pack-Objects CPU-Seconds per Clone**: Total CPU time consumed by `git-pack-objects` to assemble a response. Driven by reachability bitmaps and pack reuse.
3. **Concurrent Clone Throughput (p95/p99 Duration)**: Wall-clock clone time under 25, 50, and 100 simultaneous clients. Exposes lock contention, memory pressure, and disk IOPS saturation.
4. **Ref-Update Latency Under Contention**: Time for `git-receive-pack` to validate hooks and atomically update refs when multiple CI bots or developers push concurrently.

## Dissecting Git Operations with Trace2

Before running synthetic load tests, establish a baseline on your real repositories using `GIT_TRACE2_PERF`:

```bash
GIT_TRACE2_PERF=/tmp/git-perf.log git clone --filter=blob:none \
  https://git.example.com/org/monorepo.git /tmp/bench-repo

# Summarize major phase durations from the Trace2 perf log
awk -F'|' '/region_leave/ {
    gsub(/^[ \t]+|[ \t]+$/, "", $7);
    gsub(/^[ \t]+|[ \t]+$/, "", $9);
    printf "%-30s %s\n", $9, $7
}' /tmp/git-perf.log | head -n 20
```

On the server side, enabling `GIT_TRACE2_PERF` (or structured RPC latency metrics in Gitaly/Gitea) separates `rev-list` walk time from `pack-objects` compression time and network write stalls.

## Repeatable CLI Benchmarking with `hyperfine`

Use `hyperfine` to compare clone strategies (full vs. blobless vs. shallow vs. `bundle-uri`) with warm-up runs and statistical variance reporting:

```bash
hyperfine \
  --warmup 1 \
  --runs 5 \
  --prepare 'rm -rf /tmp/bench-clone' \
  'git clone https://git.example.com/org/monorepo.git /tmp/bench-clone' \
  'git clone --filter=blob:none https://git.example.com/org/monorepo.git /tmp/bench-clone' \
  'git clone --depth=1 --single-branch https://git.example.com/org/monorepo.git /tmp/bench-clone'
```

> [!IMPORTANT]
> Always separate **cold-cache** benchmarks from **warm-cache** benchmarks. If the server's Linux page cache holds the entire `.pack` and `.idx` files in RAM, a benchmark measures memory bandwidth rather than storage latency. Drop caches on a dedicated staging node (`sync; echo 3 > /proc/sys/vm/drop_caches`) to test worst-case cold-start behavior.

## Simulating Concurrent Smart HTTP Clones with `k6`

Single-client `hyperfine` runs miss CPU saturation and `git-upload-pack` concurrency limits. Simulate a CI thundering herd by replaying Protocol v2 `info/refs` and `git-upload-pack` requests with `k6`:

```javascript
// git-clone-load.js: Simulates concurrent Protocol v2 ls-refs + shallow fetch
import http from 'k6/http';
import { check } from 'k6';

export const options = {
  scenarios: {
    ci_herd: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: 50 },
        { duration: '1m', target: 50 },
        { duration: '15s', target: 0 },
      ],
    },
  },
};

const BASE_URL = 'https://git-staging.example.com/org/monorepo.git';
const HEADERS_V2 = {
  'Git-Protocol': 'version=2',
  'Content-Type': 'application/x-git-upload-pack-request',
};

// pkt-line encoded: command=ls-refs, ref-prefix refs/heads/main, flush (0000)
const LS_REFS_BODY =
  '0014command=ls-refs\n' +
  '0001' +
  '001aref-prefix refs/heads/main\n' +
  '0000';

export default function () {
  const discovery = http.get(`${BASE_URL}/info/refs?service=git-upload-pack`, {
    headers: { 'Git-Protocol': 'version=2' },
  });
  check(discovery, { 'discovery 200': (r) => r.status === 200 });

  const lsRefs = http.post(`${BASE_URL}/git-upload-pack`, LS_REFS_BODY, {
    headers: HEADERS_V2,
  });
  check(lsRefs, { 'ls-refs 200': (r) => r.status === 200 });
}
```

Run the load test and inspect p95/p99 latency alongside server `vmstat` / `pidstat` CPU and I/O wait:

```bash
k6 run git-clone-load.js
```

## Matching Storage `fio` Profiles to Git Workloads

When evaluating NVMe vs. network block storage (EBS `gp3`/`io2`, Ceph RBD, NFS) for Git servers, test with a mixed `fio` profile that mirrors Git's actual I/O pattern: 70% random 4 KB reads (loose objects, index lookups, refs) and 30% sequential 128 KB reads/writes (packfiles):

```bash
fio --name=git-mixed \
  --directory=/var/git/bench \
  --rw=randrw \
  --rwmixread=70 \
  --bs=4k,128k \
  --size=4G \
  --numjobs=8 \
  --iodepth=16 \
  --ioengine=libaio \
  --direct=1 \
  --group_reporting
```

Look closely at **99th-percentile completion latency (`clat` p99)** rather than average IOPS. Networked filesystems (especially NFS) often report acceptable throughput on sequential writes while exhibiting 20–50 ms p99 spikes on random `stat()`/`open()` calls across directories with thousands of loose objects.

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| **Warm Page-Cache Illusion** | Benchmarks run against a staging server whose RAM holds the entire test repo | Size test datasets larger than available RAM, or drop page caches between cold-start runs |
| **Unrepresentative Synthetic Repos** | Testing with a 1 GB repo containing 100 large binary files instead of 200,000 small source files | Generate realistic test repos with deep directory trees, 10k+ refs, and real commit graphs (e.g., mirrored open-source monorepos) |
| **Ignoring `gc` / Bitmap State** | Benchmarking immediately after `git repack -adb` hides degradation from un-bitmapped packs | Test both freshly repacked state and "dirty" state with 50+ incremental packs and loose objects |
| **Client-Side Bottleneck Attribution** | Attributing slow `git clone` to server storage when client `index-pack` CPU or DNS is the bottleneck | Inspect `GIT_TRACE2_PERF` on both client and server to isolate network TTFB from client delta resolution |
