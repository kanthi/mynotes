---
title: 'Lab P2: Full-Stack Observability, SLO Burn Rates, and pgBackRest PITR'
---

# Lab P2: Full-Stack Observability, SLO Burn Rates, and pgBackRest PITR

Production NixOS services require two orthogonal safety nets: fast detection when an error budget is burning too quickly, and deterministic point-in-time recovery (PITR) when stateful data is corrupted or deleted. This lab wires Prometheus multi-window, multi-burn-rate SLO alerting, OpenTelemetry/journald log shipping via Grafana Alloy, and PostgreSQL continuous WAL archiving with pgBackRest on NixOS.

## Topology and Instrumentation Boundaries

A single-node observability stack creates a circular dependency: when the database host exhausts memory or disk, the alerting pipeline dies with it. Separate the telemetry and backup targets from the database host:

- **Target host (`db-prod-01`)**: Runs PostgreSQL 17, `pgbackrest`, `prometheus-node-exporter`, `prometheus-postgres-exporter`, and `grafana-alloy` (replacing the deprecated `promtail` agent).
- **Observability host (`obs-prod-01`)**: Runs `prometheus`, `alertmanager`, `loki`, and `grafana` over a private WireGuard or VLAN interface.
- **Object storage (`s3://pg-wal-archive`)**: Receives encrypted pgBackRest full/differential backups and continuous Write-Ahead Log (WAL) segments.

> [!IMPORTANT]
> Never store pgBackRest repositories on the same filesystem or block device as `PGDATA`. A storage controller fault or accidental `mkfs` wipes both the primary database and its recovery chain.

## Multi-Window, Multi-Burn-Rate SLO Alerting

Threshold alerts on CPU utilization or raw 5xx counts generate alert fatigue without measuring user impact. Service Level Objectives (SLOs) quantify reliability using a Service Level Indicator (SLI) and an error budget. For a 99.9% availability SLO over a 30-day window, the monthly error budget is $1 - 0.999 = 0.1\%$ ($43.2$ minutes of total outage equivalent).

A **burn rate** of $1$ consumes the entire 30-day budget in exactly 30 days. A burn rate of $14.4$ consumes 2% of the 30-day budget in 1 hour, and a burn rate of $6$ consumes 5% of the budget in 6 hours. Pairing a long window with a short confirmation window prevents paging on transient blips that have already recovered.

### Recording Rules and Burn-Rate Alerts in NixOS

Define Prometheus recording rules and alerting rules directly in `services.prometheus.ruleFiles` using `pkgs.writeText` so `promtool check rules` validates syntax at build time.

```nix
# modules/observability/prometheus-slo.nix
{ pkgs, ... }:
let
  sloRules = pkgs.writeText "slo-burn-rate-rules.yml" ''
    groups:
      - name: api_slo_recordings
        interval: 30s
        rules:
          - record: job:http_requests:rate5m
            expr: sum by (job) (rate(http_requests_total[5m]))

          - record: job:http_request_errors:rate5m
            expr: |
              sum by (job) (rate(http_requests_total{status=~"5.."}[5m]))
              /
              job:http_requests:rate5m

          - record: job:http_request_errors:ratio_rate1h
            expr: |
              sum by (job) (rate(http_requests_total{status=~"5.."}[1h]))
              /
              sum by (job) (rate(http_requests_total[1h]))

          - record: job:http_request_errors:ratio_rate6h
            expr: |
              sum by (job) (rate(http_requests_total{status=~"5.."}[6h]))
              /
              sum by (job) (rate(http_requests_total[6h]))

          - record: job:http_request_errors:ratio_rate30m
            expr: |
              sum by (job) (rate(http_requests_total{status=~"5.."}[30m]))
              /
              sum by (job) (rate(http_requests_total[30m]))

      - name: api_slo_alerts
        rules:
          - alert: ApiErrorBudgetBurnFast
            expr: |
              (
                job:http_request_errors:ratio_rate1h > (14.4 * 0.001)
                and
                job:http_request_errors:rate5m > (14.4 * 0.001)
              )
            for: 2m
            labels:
              severity: page
              slo: availability-99.9
            annotations:
              summary: "Fast error budget burn on {{ $labels.job }}"
              description: "1h burn rate exceeds 14.4x (2% monthly budget/hour)."

          - alert: ApiErrorBudgetBurnSlow
            expr: |
              (
                job:http_request_errors:ratio_rate6h > (6 * 0.001)
                and
                job:http_request_errors:ratio_rate30m > (6 * 0.001)
              )
            for: 15m
            labels:
              severity: ticket
              slo: availability-99.9
            annotations:
              summary: "Sustained error budget burn on {{ $labels.job }}"
              description: "6h burn rate exceeds 6x (5% monthly budget in 6h)."
  '';
in
{
  services.prometheus = {
    enable = true;
    checkConfig = "syntax-only";
    ruleFiles = [ sloRules ];
    scrapeConfigs = [
      {
        job_name = "node";
        scrape_interval = "15s";
        static_configs = [
          { targets = [ "db-prod-01.internal:9100" ]; }
        ];
      }
      {
        job_name = "postgres";
        scrape_interval = "15s";
        static_configs = [
          { targets = [ "db-prod-01.internal:9187" ]; }
        ];
      }
    ];
  };
}
```

> [!TIP]
> Set `services.prometheus.checkConfig = "syntax-only"` when scrape targets or secret files are resolved at runtime, or `"full"` in CI when all referenced files exist in the Nix store.

### Verifying Burn-Rate Math Against Synthetic Traffic

Test the recording and alerting logic locally with `promtool` before deploying to `obs-prod-01`. Create a temporary unit test file and run it inside an ephemeral `nix shell`:

```bash
cat <<'EOF' > /tmp/slo-test.yml
rule_files:
  - /tmp/slo-rules.yml
evaluation_interval: 1m
tests:
  - interval: 1m
    input_series:
      - series: 'http_requests_total{job="checkout",status="200"}'
        values: '0+1000x70'
      - series: 'http_requests_total{job="checkout",status="500"}'
        values: '0+20x70'
    alert_rule_test:
      - eval_time: 65m
        alertname: ApiErrorBudgetBurnFast
        exp_alerts:
          - exp_labels:
              job: checkout
              severity: page
              slo: availability-99.9
EOF

nix shell nixpkgs#prometheus -c promtool test rules /tmp/slo-test.yml
```

Here, 20 errors out of 1020 total requests per minute yields an error ratio of $0.0196$, which exceeds $14.4 \times 0.001 = 0.0144$ on both the 5-minute and 1-hour windows.

## Journald and PostgreSQL Telemetry with Grafana Alloy

Grafana Alloy replaces Promtail and the legacy Grafana Agent with an OpenTelemetry-native, River-configured collector. On `db-prod-01`, Alloy tails systemd journald units and forwards structured logs to Loki on `obs-prod-01` while attaching host and systemd unit labels.

```nix
# modules/observability/alloy-agent.nix
{ pkgs, config, ... }:
let
  alloyConfig = pkgs.writeText "config.alloy" ''
    loki.relabel "journal" {
      forward_to = []

      rule {
        source_labels = ["__journal__systemd_unit"]
        target_label  = "unit"
      }
      rule {
        source_labels = ["__journal__hostname"]
        target_label  = "host"
      }
      rule {
        source_labels = ["__journal_priority_keyword"]
        target_label  = "level"
      }
    }

    loki.source.journal "systemd" {
      max_age       = "12h"
      relabel_rules = loki.relabel.journal.rules
      forward_to    = [loki.write.central.receiver]
    }

    loki.write "central" {
      endpoint {
        url = "http://obs-prod-01.internal:3100/loki/api/v1/push"
      }
    }
  '';
in
{
  services.alloy = {
    enable = true;
    configPath = alloyConfig;
  };

  # Allow Alloy's dynamic or dedicated user to read /var/log/journal
  systemd.services.alloy.serviceConfig = {
    SupplementaryGroups = [ "systemd-journal" ];
  };
}
```

### Exposing PostgreSQL Metrics Without Superuser Credentials

Configure `services.prometheus.exporters.postgres` with `runAsLocalSuperUser = false` and a dedicated least-privilege `postgres_exporter` role using Unix socket peer authentication.

```nix
# modules/observability/postgres-exporter.nix
{ ... }:
{
  services.postgresql.ensureUsers = [
    {
      name = "postgres_exporter";
      ensureDBOwnership = false;
    }
  ];

  services.prometheus.exporters.postgres = {
    enable = true;
    listenAddress = "10.10.0.21";
    port = 9187;
    runAsLocalSuperUser = false;
    dataSourceName = "user=postgres_exporter database=postgres host=/run/postgresql sslmode=disable";
  };
}
```

Grant `pg_monitor` to `postgres_exporter` in a post-start SQL hook or migration script (`GRANT pg_monitor TO postgres_exporter;`) so it can read `pg_stat_activity`, `pg_stat_replication`, and `pg_stat_bgwriter` without `SUPERUSER` privileges.

## Continuous WAL Archiving and PITR with pgBackRest

Logical dumps (`pg_dump`) capture a single point in time and impose heavy read load on large tables. Physical base backups combined with continuous WAL archiving allow recovery to any transaction timestamp or LSN (Log Sequence Number) up to the moment of failure.

### Declarative pgBackRest and PostgreSQL Configuration

PostgreSQL executes `archive_command` as the `postgres` user. Because `pgbackrest` requires S3 credentials and repository encryption passphrases, keep secrets out of `/nix/store` by referencing a `sops-nix` or `agenix` rendered environment/include file with `0400` permissions owned by `postgres`.

```nix
# modules/database/pgbackrest.nix
{ pkgs, config, ... }:
{
  environment.systemPackages = [ pkgs.pgbackrest ];

  services.postgresql = {
    enable = true;
    package = pkgs.postgresql_17;
    settings = {
      wal_level = "replica";
      archive_mode = "on";
      archive_command = "${pkgs.pgbackrest}/bin/pgbackrest --stanza=prod-main archive-push %p";
      archive_timeout = "60s";
      max_wal_senders = 4;
      restore_command = "${pkgs.pgbackrest}/bin/pgbackrest --stanza=prod-main archive-get %f %p";
    };
  };

  environment.etc."pgbackrest/pgbackrest.conf".text = ''
    [global]
    repo1-type=s3
    repo1-s3-bucket=prod-pg-wal-archive
    repo1-s3-endpoint=s3.internal.example.net
    repo1-s3-region=us-east-1
    repo1-path=/pgbackrest
    repo1-retention-full=4
    repo1-retention-diff=14
    repo1-cipher-type=aes-256-cbc
    process-max=4
    compress-type=zst
    compress-level=3
    start-fast=y

    [global:archive-push]
    compress-level=1

    [prod-main]
    pg1-path=/var/lib/postgresql/17
    pg1-user=postgres
    pg1-socket-path=/run/postgresql
  '';

  systemd.services.pgbackrest-stanza-init = {
    description = "Initialize pgBackRest stanza";
    after = [ "postgresql.service" ];
    requires = [ "postgresql.service" ];
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      Type = "oneshot";
      User = "postgres";
      RemainAfterExit = true;
      ExecStart = "${pkgs.pgbackrest}/bin/pgbackrest --stanza=prod-main stanza-create";
    };
  };

  systemd.services.pgbackrest-backup-full = {
    description = "pgBackRest full backup";
    after = [ "postgresql.service" ];
    serviceConfig = {
      Type = "oneshot";
      User = "postgres";
      EnvironmentFile = config.sops.secrets."pgbackrest-s3-env".path;
      ExecStart = "${pkgs.pgbackrest}/bin/pgbackrest --stanza=prod-main --type=full backup";
    };
  };

  systemd.timers.pgbackrest-backup-full = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "Sun 02:00:00";
      Persistent = true;
    };
  };

  systemd.services.pgbackrest-backup-diff = {
    description = "pgBackRest differential backup";
    after = [ "postgresql.service" ];
    serviceConfig = {
      Type = "oneshot";
      User = "postgres";
      EnvironmentFile = config.sops.secrets."pgbackrest-s3-env".path;
      ExecStart = "${pkgs.pgbackrest}/bin/pgbackrest --stanza=prod-main --type=diff backup";
    };
  };

  systemd.timers.pgbackrest-backup-diff = {
    wantedBy = [ "timers.target" ];
    timerConfig = {
      OnCalendar = "Mon..Sat 02:00:00";
      Persistent = true;
    };
  };
}
```

> [!WARNING]
> Ensure `PGBACKREST_REPO1_S3_KEY`, `PGBACKREST_REPO1_S3_KEY_SECRET`, and `PGBACKREST_REPO1_CIPHER_PASS` are injected into PostgreSQL's own `systemd.services.postgresql.serviceConfig.EnvironmentFile` as well. Otherwise `archive-push` invoked by the PostgreSQL archiver process will fail with missing S3 credentials.

### Verifying WAL Archiving and Executing a PITR Drill

A backup that has never been restored is an unverified assumption. Run `pgbackrest check` to validate that PostgreSQL can push a test WAL segment and that pgBackRest can read it back from S3:

```bash
sudo -u postgres env $(cat /run/secrets/pgbackrest-s3-env) \
  pgbackrest --stanza=prod-main check
```

To simulate accidental data loss (`DROP TABLE orders;`) and recover to 10 seconds before the drop:

```bash
# 1. Record the target timestamp before the destructive query
date -u +"%Y-%m-%d %H:%M:%S+00"
# Example output: 2026-12-04 01:45:12+00

# 2. Stop PostgreSQL cleanly (or isolate the node)
sudo systemctl stop postgresql

# 3. Restore to the target timestamp using --delta to reuse unchanged files
sudo -u postgres env $(cat /run/secrets/pgbackrest-s3-env) \
  pgbackrest --stanza=prod-main \
    --delta \
    --type=time \
    --target="2026-12-04 01:45:12+00" \
    --target-action=promote \
    restore

# 4. Start PostgreSQL and verify the recovered table
sudo systemctl start postgresql
sudo -u postgres psql -c "SELECT count(*) FROM orders;"
```

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| WAL archive backlog fills `pg_wal` | `FATAL: could not write to file "pg_wal/...": No space left on device` | `archive_command` fails (expired S3 key or network partition), preventing PostgreSQL from recycling WAL segments | Alert on `pg_stat_archiver_failed_count` growth and `pg_wal` directory size; set `archive_command` timeout and monitor `pgbackrest check` |
| Burn-rate alert never fires during outage | Traffic drops to zero, error ratio evaluates to `NaN` | `0 / 0` in PromQL produces `NaN`, which evaluates false in comparisons | Add `or vector(0)` or monitor synthetic blackbox probe `probe_success` alongside request-driven SLIs |
| Alloy silently drops journal logs | Missing logs in Grafana during log bursts | Default `loki.write` buffer saturation or DNS failure to `obs-prod-01` | Pin `obs-prod-01` IP or internal WireGuard address; monitor `loki_write_dropped_entries_total` |
| PITR restores past the destructive query | Recovered database still lacks the dropped table | Clock skew between operator workstation and PostgreSQL server, or `--target` specified in local time instead of UTC | Always query `SELECT now();` on PostgreSQL before maintenance and pass explicit `+00` UTC timestamps to `--target` |
