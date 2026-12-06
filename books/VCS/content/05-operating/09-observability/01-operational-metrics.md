---
title: Operational Metrics
---

# Operational Metrics

Operational metrics measure the availability, saturation, and latency of version control infrastructure in real time. Unlike standard web services, Git hosting workloads are highly bimodal: millions of sub-second `ls-refs` metadata checks coexist with multi-gigabyte `git-upload-pack` clones that can pin CPU cores and saturate network interfaces for minutes.

Averaging latency or throughput across all Git endpoints hides user-facing outages. Effective monitoring separates read-path (`upload-pack`), write-path (`receive-pack`), control-plane API, and background job queues.

## Core Git Server Metrics

Instrument every Git server tier using the RED (Rate, Errors, Duration) and USE (Utilization, Saturation, Errors) methods:

| Subsystem | Key Metrics | Healthy Baseline | Saturation Signal |
| :--- | :--- | :--- | :--- |
| **Read Path** (`upload-pack`) | Active clones, `pack-objects` CPU %, bytes/sec | CPU < 70%, zero queued clones | `pack-objects` threads > CPU cores, OOM kills |
| **Write Path** (`receive-pack`) | Push rate, hook execution duration, lock wait | Hook p99 < 2s | `cannot lock ref` errors, hook timeouts |
| **Control Plane** (API / Web) | HTTP 5xx rate, DB connection pool wait | Pool wait < 10ms, 5xx < 0.1% | Pool exhaustion, slow SQL queries on `merge_requests` |
| **Async Workers** (Webhooks / CI) | Queue depth, job age, delivery failure rate | Queue age < 5s | Growing queue lag, webhook retry storms |

## Extracting Pack-Negotiation Telemetry with `GIT_TRACE2_EVENT`

Modern Git (2.22+, significantly expanded in 2.38–2.46) emits structured JSON telemetry via `GIT_TRACE2_EVENT`. Setting this environment variable in the Git server wrapper captures exact timings for ref advertisement, `pack-objects` delta compression, and reachability bitmap usage without modifying Git itself:

```bash
#!/usr/bin/env bash
# Enable structured Trace2 JSON telemetry for server-side Git invocations
export GIT_TRACE2_EVENT="/var/log/git/trace2-events.jsonl"
export GIT_TRACE2_BRIEF=1

# Example: run git-upload-pack in stateless-rpc mode or inspect a local clone
git clone --bare /var/opt/vcs/repositories/org/app.git /tmp/test-app.git
```

Inspecting the resulting JSON lines reveals where time was spent inside `pack-objects`:

```bash
jq -c 'select(.event == "region_leave" or .event == "data") | {event, category, label, t_rel, value}' \
  /var/log/git/trace2-events.jsonl | head -n 10
```

Key `Trace2` data points to aggregate into metrics:

- `pack-objects` phase durations: `enumerate-objects`, `prepare-pack`, and `write-pack-file`. A sudden spike in `enumerate-objects` indicates missing or stale reachability bitmaps.
- `negotiation` round-trip count: high `have`/`want` rounds from misconfigured CI clients increase HTTP request load.

## Prometheus Alerting Rules

The following Prometheus alerting rules (`vcs-alerts.yml`) detect `pack-objects` saturation, `receive-pack` hook bottlenecks, and webhook queue backpressure before developers experience timeouts:

```yaml
groups:
  - name: vcs_operational_alerts
    rules:
      - alert: GitUploadPackSaturation
        expr: |
          sum by (instance) (vcs_git_active_upload_pack_processes)
            / on(instance) count by (instance) (node_cpu_seconds_total{mode="idle"}) > 0.85
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "High concurrent git-upload-pack load on {{ $labels.instance }}"
          description: "Active upload-pack processes exceed 85% of CPU core count for 5m."

      - alert: GitReceivePackHookSlow
        expr: |
          histogram_quantile(0.99,
            sum by (le, instance) (rate(vcs_git_receive_pack_hook_duration_seconds_bucket[5m]))
          ) > 5
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "Push hooks exceeding 5s p99 on {{ $labels.instance }}"
          description: "Slow pre-receive/post-receive hooks are stalling developer pushes."

      - alert: WebhookDeliveryBacklog
        expr: vcs_webhook_queue_depth > 1000
        for: 3m
        labels:
          severity: warning
        annotations:
          summary: "Webhook queue depth above 1000"
          description: "CI triggers and external integrations are delayed."
```

> [!TIP]
> Track **clone amplification** by comparing `vcs_git_upload_pack_bytes_total` against repository size and active developer count. A single misconfigured CI workflow omitting `fetch-depth: 1` or caching `.git` can generate 80% of a platform's outbound bandwidth and `pack-objects` CPU load.

## Failure Modes in Operational Metrics

- **High-cardinality label explosion**: Attaching `repo="org/name"` or `user="alice"` to every Prometheus histogram across 50,000 repositories creates millions of time series and crashes Prometheus TSDB. Keep Prometheus labels bounded (`instance`, `shard`, `protocol`, `status`) and push per-repo breakdowns to logs or top-K exporters.
- **Masking tail latency with unweighted averages**: Mixing `git ls-remote` (`20ms`) and full monorepo clones (`180s`) into a single `git_request_duration_seconds` histogram hides clone degradation. Always split metrics by Git service (`upload-pack` vs `receive-pack` vs `info/refs`).
- **Ignoring `pack-objects` memory pressure**: `git pack-objects` allocates large delta-window buffers (`pack.windowMemory`). If monitoring tracks only CPU and not cgroup memory usage (`container_memory_working_set_bytes`), concurrent clones will trigger silent OOM kills (`SIGKILL`) mid-stream.
