---
title: Log Aggregation
---

# Log Aggregation

Version control platforms emit heterogeneous logs across multiple protocols and runtimes: `sshd` authentication records, HTTPS reverse-proxy access logs, application API logs, `GIT_TRACE2_EVENT` JSON streams, webhook delivery workers, and PostgreSQL slow-query logs. When a developer reports that `git push` hung or a CI job received HTTP `429`, isolating the cause requires centralizing and correlating these streams in a single queryable backend (such as Grafana Loki, OpenSearch, or ClickHouse).

## Log Sources and Correlation Keys

Every log source captures a different slice of a single user action:

| Component | Format | Key Fields to Retain |
| :--- | :--- | :--- |
| **Ingress Proxy** (NGINX / Envoy) | JSON | `request_id`, `remote_addr`, `status`, `uri`, `request_time`, `upstream_response_time` |
| **SSH Bastion / Git-SSH** | Syslog / JSON | `session_id`, `key_fingerprint`, `username`, `git_command`, `repo_path` |
| **Git Server / Storage** (Gitaly / Forgejo) | JSON | `correlation_id`, `grpc.method`, `git.exit_code`, `pack_objects_ms`, `bytes_written` |
| **Webhook / CI Queue** | JSON | `correlation_id`, `hook_id`, `target_url`, `http_status`, `retry_count` |
| **PostgreSQL** | JSON / CSV | `duration_ms`, `query`, `application_name`, `pid` |

To stitch these together, propagate a `correlation_id` (or W3C `traceparent`) from the ingress edge into the application server, Git storage RPCs, and background job payloads.

## Redaction and Structured Pipeline (OpenTelemetry Collector)

VCS logs routinely risk leaking credentials: Basic Auth headers, OAuth tokens in query parameters (`?private_token=...`), webhook HMAC secrets, and `git clone https://oauth2:TOKEN@...` URLs passed by misconfigured CI scripts. Always redact sensitive patterns at the collection agent before logs leave the host.

The following OpenTelemetry Collector pipeline tails Git server and ingress JSON logs, masks tokens in URLs and headers, and forwards structured records to an observability backend:

```yaml
receivers:
  filelog/vcs:
    include:
      - /var/log/vcs/*.jsonl
      - /var/log/nginx/vcs-access.json
    start_at: end
    operators:
      - type: json_parser
        timestamp:
          parse_from: attributes.ts
          layout: "%Y-%m-%dT%H:%M:%S.%LZ"

processors:
  batch:
    timeout: 2s
    send_batch_size: 1024

  transform/redact:
    log_statements:
      - context: log
        statements:
          # Mask embedded credentials in Git HTTPS URLs (https://user:token@host)
          - replace_pattern(attributes["uri"], "://[^:@/]+:[^@/]+@", "://REDACTED:REDACTED@")
          - replace_pattern(attributes["msg"], "(?i)(bearer|token|glpat-|ghp_)[a-zA-Z0-9_\\-]{8,}", "REDACTED_TOKEN")

exporters:
  otlphttp/loki:
    endpoint: https://logs.internal.example.com/otlp

service:
  pipelines:
    logs:
      receivers: [filelog/vcs]
      processors: [transform/redact, batch]
      exporters: [otlphttp/loki]
```

> [!CAUTION]
> Never log raw HTTP `Authorization` headers or SSH agent forwarding payloads. Even internal observability clusters are high-value targets; a leaked Personal Access Token in a log index grants immediate repository read/write access.

## Querying Aggregated Logs for Diagnostics

Once logs are centralized with `correlation_id` and structured attributes, common operational incidents become single-query investigations.

Using LogQL (Loki) to find slow `git-upload-pack` requests exceeding 30 seconds:

```text
{service="vcs-git"} | json | grpc_method="SSHUploadPack" or uri=~".*/git-upload-pack" | duration_ms > 30000
```

Using `jq` on archived JSONL logs to identify which client IP or token is triggering `429 Too Many Requests` storms:

```bash
jq -r 'select(.status == 429) | [.ts, .remote_addr, .user_id // "anon", .uri] | @tsv' \
  /var/log/nginx/vcs-access.json | sort | uniq -c | sort -rn | head -n 20
```

## Failure Modes in Log Aggregation

- **Blocking application stdout on shipper backpressure**: If the log collector stalls and the Git server writes synchronously to a pipe or local disk without rotation, `sshd` or `git-receive-pack` processes hang waiting on `write(1, ...)`. Use asynchronous file-based tailing with strict `logrotate` size caps (`maxsize 500M`, `copytruncate` or `USR1` reload).
- **Unbounded JSON field explosion**: Indexing arbitrary user-supplied commit messages or branch names as dynamic keyword fields in OpenSearch can exhaust cluster mapping limits. Restrict indexed fields to a fixed schema (`correlation_id`, `repo`, `user_id`, `action`, `status`, `duration_ms`).
- **Missing `sshd` pre-auth failures**: Aggregating only application-layer logs misses brute-force SSH key spraying and invalid-user probes that fail inside `sshd` before reaching the Git shell wrapper. Always ship `/var/log/auth.log` or `systemd-journald` `sshd` units alongside application logs.
