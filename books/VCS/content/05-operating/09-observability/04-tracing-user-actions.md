---
title: Tracing User Actions
---

# Tracing User Actions

When a single `git push` triggers a `pre-receive` policy check, updates a bare repository, fires three webhooks, and starts a CI pipeline, logs alone scatter the story across five services. Distributed tracing links every hop under one `trace_id`, allowing engineers to measure exact latency per subsystem and reconstruct security incidents from initial authentication to downstream deployment.

## End-to-End Trace Propagation Across VCS Boundaries

A complete user-action trace spans three protocol boundaries:

```text
1. Edge (SSH / HTTPS)     [traceparent: 00-4bf92f35...-01]
       │
2. Auth & Policy Check    [span: auth.verify_key / branch_protection]
       │
3. Git Storage Engine     [span: ReceivePack -> pre-receive -> post-receive]
       │
4. Async Event Bus        [span: webhook.enqueue -> webhook.deliver (CI)]
```

Because Git's wire protocol (`git-upload-pack` / `git-receive-pack`) does not natively carry HTTP trace headers inside the SSH or packfile stream, the server-side gateway must inject `TRACEPARENT` (W3C Trace Context) and `GIT_TRACE2_EVENT` into the child Git process environment before `exec()`ing `git-receive-pack`.

## Correlating `GIT_TRACE2_EVENT` with OpenTelemetry

Git's `Trace2` subsystem assigns every process tree a unique session ID (`sid`) and records hierarchical `region_enter` / `region_leave` and `child_start` / `child_exit` events in JSON. Wrapping `git` invocations with an OpenTelemetry-aware shim converts `Trace2` events into child spans under the parent request's `trace_id`.

The following runnable Python script executes a `git` command with `GIT_TRACE2_EVENT` enabled, parses the resulting JSONL stream, and prints the hierarchical span tree with durations:

```python
#!/usr/bin/env python3
"""Run a Git command with GIT_TRACE2_EVENT and render a span timeline."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def run_with_trace2(git_args: list[str]) -> list[dict]:
    with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False) as tmp:
        trace_path = Path(tmp.name)

    env = os.environ.copy()
    env["GIT_TRACE2_EVENT"] = str(trace_path)
    env["GIT_TRACE2_BRIEF"] = "0"

    try:
        subprocess.run(["git", *git_args], env=env, check=False)
        events = [
            json.loads(line)
            for line in trace_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    finally:
        trace_path.unlink(missing_ok=True)

    return events


def print_spans(events: list[dict]) -> None:
    for ev in events:
        etype = ev.get("event")
        if etype in ("start", "cmd_name", "region_enter", "region_leave", "exit"):
            sid = ev.get("sid", "")[-12:]
            t_rel = ev.get("t_rel", 0.0)
            detail = (
                ev.get("label")
                or ev.get("name")
                or str(ev.get("argv", ""))
                or f"code={ev.get('code')}"
            )
            print(f"[{sid}] {t_rel:8.4f}s  {etype:<13} {ev.get('category', '-'):<12} {detail}")


if __name__ == "__main__":
    args = sys.argv[1:] or ["status", "--short"]
    print_spans(run_with_trace2(args))
```

Running this wrapper against `git log -n 5` or `git rev-list --count HEAD` exposes exactly how much wall-clock time was spent in `index`, `pack-objects`, or `hook` execution.

## Reconstructing an Incident Timeline

During a security investigation—such as an unauthorized commit appearing on a release branch or a secret leaked into CI—use `trace_id` and `correlation_id` to answer four questions in sequence:

1. **Entry point**: Which `remote_addr`, TLS client certificate, or SSH key fingerprint opened the session?
2. **Authorization context**: Which RBAC role or Personal Access Token scope permitted the write? Did an admin temporarily disable branch protection immediately prior?
3. **Ref transition**: What were `old_oid` and `new_oid` in `receive-pack`, and did `pre-receive` hooks (secret scanning, signature verification) execute and pass?
4. **Blast radius**: Which webhook deliveries and CI jobs were spawned from `new_oid`, and did any runner expose deployment secrets?

> [!TIP]
> Propagate the `traceparent` header inside outgoing webhook HTTP requests from your VCS platform to your CI/CD controller (Jenkins, GitLab Runner, Argo Events, or GitHub Actions). This connects a developer's `git push` directly to the resulting container build and Kubernetes rollout in a single trace waterfall.

## Failure Modes in User-Action Tracing

- **Head-based sampling dropping rare anomalies**: Sampling 1% of all requests at the ingress proxy works for latency averages, but it discards 99% of rare security events like `push --force` or `403 Forbidden` bursts. Always apply **tail-based sampling** or force-sample (`sampled=1`) on all write operations (`receive-pack`), `4xx`/`5xx` responses, and admin API calls.
- **Lost context across async job queues**: Enqueuing a webhook or repository mirror job in Redis/Sidekiq without serializing `traceparent` into the job metadata breaks the trace at the queue boundary.
- **Unbounded `GIT_TRACE2_EVENT` file growth**: Enabling `GIT_TRACE2_EVENT` globally on a busy Git server without writing to a ring-buffered pipe or rotating daemon will fill `/var/log` within hours. Scope `Trace2` capture to sampled requests, specific repositories, or a streaming collector socket.
