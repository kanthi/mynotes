---
title: Observability patterns
---

# Observability patterns

Declarative configuration eliminates configuration drift in telemetry pipelines—every scrape target, relabel rule, log parser, and alert threshold is evaluated from the same NixOS module graph as the services it monitors. Yet observability systems also manage high-churn mutable state: write-ahead logs, TSDB blocks, journald ring buffers, and OTLP queues. Production reliability depends on pairing immutable pipeline definitions with explicit retention, cardinality, and network-isolation boundaries.

## Telemetry architecture on NixOS

A resilient NixOS observability stack separates collection from storage and keeps every exporter off public interfaces:

1. **Host-local collection**: `systemd-journald` captures structured logs from all units; lightweight exporters (`prometheus-node-exporter`, `prometheus-systemd-exporter`, `smartctl_exporter`) or unified agents (`grafana-alloy`, `vector`) expose metrics on `127.0.0.1` or a private WireGuard interface.
2. **Central aggregation**: Prometheus, VictoriaMetrics, Loki, and Tempo (or an OpenTelemetry Collector gateway) pull or receive telemetry over authenticated, encrypted links.
3. **Evaluation-time wiring**: NixOS options in `services.prometheus`, `services.loki`, and `services.opentelemetry-collector` validate YAML/JSON structures at build time via `pkgs.formats` so malformed scrape configs fail `nixos-rebuild` before reaching production.

> [!IMPORTANT]
> Never bind Prometheus exporters (`9100`, `9558`, `9187`) to `0.0.0.0` with `openFirewall = true` on internet-facing hosts. Exporters leak kernel versions, active systemd unit names, mount layouts, and process command lines. Bind to `127.0.0.1` or a private mesh interface (`wg0`/`tailscale0`).

## Structured logging with journald and shippers

Every `systemd` service on NixOS writes stdout and stderr to `systemd-journald` with automatic metadata (`_SYSTEMD_UNIT`, `_PID`, `SYSLOG_IDENTIFIER`, `PRIORITY`). Before adding a log shipper, bound `journald` disk usage so verbose services cannot exhaust `/var/log/journal`:

```nix
{ ... }:
{
  services.journald.extraConfig = ''
    SystemMaxUse=2G
    SystemKeepFree=4G
    MaxFileSec=1week
    MaxRetentionSec=1month
    RateLimitIntervalSec=30s
    RateLimitBurst=10000
  '';
}
```

### Shipping logs with Grafana Alloy or Vector

In 2025–2026 deployments, **Grafana Alloy** (`services.alloy`) and **Vector** (`services.vector`) replace legacy `promtail` setups because both handle logs, metrics, and OTLP traces in a single process.

The following configuration runs Vector with `systemd-journald` as its source, drops debug noise from noisy units, and ships structured JSON batches to Loki:

```nix
{ config, ... }:
{
  services.vector = {
    enable = true;
    journaldAccess = true; # adds vector user to systemd-journal group
    settings = {
      sources.journald = {
        type = "journald";
        current_boot_only = true;
      };

      transforms.filter_noise = {
        type = "filter";
        inputs = [ "journald" ];
        condition = ''
          .PRIORITY != "7" || ._SYSTEMD_UNIT == "myapp.service"
        '';
      };

      sinks.loki = {
        type = "loki";
        inputs = [ "filter_noise" ];
        endpoint = "https://loki.internal.example:3100";
        encoding.codec = "json";
        labels = {
          host = config.networking.hostName;
          unit = "{{ _SYSTEMD_UNIT }}";
        };
      };
    };
  };
}
```

> [!WARNING]
> Setting `journaldAccess = true` (or adding `SupplementaryGroups = [ "systemd-journal" ]` to custom shippers) grants read access to **all** system and kernel journal entries, including any accidental secret logged by an unrelated unit. Isolate high-sensitivity services with `LogNamespace=` if multi-tenant log separation is required.

## Metrics collection and scrape hygiene

NixOS provides first-class modules for Prometheus (`services.prometheus`) and its exporters (`services.prometheus.exporters.*`). Always enable the `systemd` exporter alongside `node` so unit state transitions (`active`, `failed`, `activating`) are tracked without parsing logs.

```nix
{ config, ... }:
{
  services.prometheus.exporters = {
    node = {
      enable = true;
      listenAddress = "127.0.0.1";
      port = 9100;
      enabledCollectors = [
        "systemd"
        "processes"
        "ethtool"
      ];
    };

    systemd = {
      enable = true;
      listenAddress = "127.0.0.1";
      port = 9558;
    };
  };
}
```

### Centralized Prometheus with retention and relabeling

When running Prometheus directly on a NixOS monitoring host, specify both time-based and size-based retention (`--storage.tsdb.retention.time` and `--storage.tsdb.retention.size`) in `extraFlags`, and drop high-cardinality labels at scrape time:

```nix
{ ... }:
{
  services.prometheus = {
    enable = true;
    listenAddress = "127.0.0.1";
    port = 9090;
    retentionTime = "30d";
    extraFlags = [
      "--storage.tsdb.retention.size=40GB"
      "--web.enable-lifecycle"
    ];

    scrapeConfigs = [
      {
        job_name = "nodes";
        scrape_interval = "15s";
        static_configs = [
          {
            targets = [
              "10.100.0.10:9100"
              "10.100.0.11:9100"
            ];
            labels.env = "production";
          }
        ];
      }
      {
        job_name = "systemd";
        scrape_interval = "30s";
        static_configs = [
          {
            targets = [
              "10.100.0.10:9558"
              "10.100.0.11:9558"
            ];
          }
        ];
        # Drop ephemeral scope units that cause unbounded series growth
        metric_relabel_configs = [
          {
            source_labels = [ "name" ];
            regex = "(session-.*\\.scope|run-.*\\.scope)";
            action = "drop";
          }
        ];
      }
    ];
  };
}
```

> [!TIP]
> Ephemeral `run-*.scope` and `session-*.scope` units from SSH logins or `systemd-run` invocations are the most common source of TSDB cardinality explosions on NixOS. Dropping them via `metric_relabel_configs` keeps `systemd_unit_state` bounded to persistent services.

## OpenTelemetry Collector pipelines

For applications emitting OTLP traces, metrics, and logs, `services.opentelemetry-collector` provides a declarative pipeline without coupling application code to specific backends:

```nix
{ ... }:
{
  services.opentelemetry-collector = {
    enable = true;
    settings = {
      receivers.otlp.protocols = {
        grpc.endpoint = "127.0.0.1:4317";
        http.endpoint = "127.0.0.1:4318";
      };

      processors = {
        memory_limiter = {
          check_interval = "1s";
          limit_mib = 512;
          spike_limit_mib = 128;
        };
        batch = {
          send_batch_size = 1024;
          timeout = "5s";
        };
      };

      exporters = {
        otlp.endpoint = "tempo.internal.example:4317";
        prometheusremotewrite.endpoint = "http://127.0.0.1:9090/api/v1/write";
      };

      service.pipelines = {
        traces = {
          receivers = [ "otlp" ];
          processors = [ "memory_limiter" "batch" ];
          exporters = [ "otlp" ];
        };
        metrics = {
          receivers = [ "otlp" ];
          processors = [ "memory_limiter" "batch" ];
          exporters = [ "prometheusremotewrite" ];
        };
      };
    };
  };
}
```

Always include `memory_limiter` as the first processor in every OTel pipeline; without it, a downstream backend outage causes the collector's batch queues to grow until the Linux OOM killer terminates the unit.

## Declarative alerting and systemd failure hooks

Keep alerting rules alongside the NixOS module that defines the service, so threshold changes are reviewed in the same commit as capacity changes:

```nix
{ pkgs, ... }:
{
  services.prometheus.rules = [
    (builtins.toJSON {
      groups = [
        {
          name = "nixos-host-health";
          rules = [
            {
              alert = "SystemdUnitFailed";
              expr = ''systemd_unit_state{state="failed"} == 1'';
              "for" = "2m";
              labels.severity = "critical";
              annotations = {
                summary = "Unit {{ $labels.name }} failed on {{ $labels.instance }}";
              };
            }
            {
              alert = "RootFilesystemNearlyFull";
              expr = ''
                (node_filesystem_avail_bytes{mountpoint="/"} /
                 node_filesystem_size_bytes{mountpoint="/"}) < 0.10
              '';
              "for" = "5m";
              labels.severity = "warning";
              annotations = {
                summary = "Less than 10% free space on / for {{ $labels.instance }}";
              };
            }
          ];
        }
      ];
    })
  ];
}
```

For critical single-host services where Prometheus might itself be down, attach a lightweight `OnFailure` systemd unit that posts directly to a webhook or writes a high-priority marker to a monitored endpoint.

## Failure modes and verification

| Failure mode | Symptom | Root cause | Fix |
| :--- | :--- | :--- | :--- |
| TSDB disk exhaustion | Prometheus enters crash-loop with `no space left on device` | Unbounded `retentionTime` without `--storage.tsdb.retention.size` | Set explicit `retention.size` below 80% of `/var/lib/prometheus2` capacity |
| Cardinality explosion | Prometheus RSS spikes and query latency exceeds 10s | Scraping `run-*.scope` or unbounded HTTP path labels | Drop ephemeral scopes in `metric_relabel_configs` |
| Missing journal logs | Shipper starts cleanly but forwards zero lines | Service runs with `DynamicUser=true` without `systemd-journal` group | Enable `journaldAccess = true` or add `SupplementaryGroups = [ "systemd-journal" ]` |
| Exposed host internals | External scanners enumerate kernel and systemd units | `openFirewall = true` or `listenAddress = "0.0.0.0"` on exporters | Bind exporters to `127.0.0.1` or private WireGuard IP |

Verify active listeners and scrape health after `nixos-rebuild switch`:

```bash
# Confirm exporters are bound only to localhost or private mesh
ss -tlnp | grep -E '9100|9558|9090|4317'

# Verify Prometheus configuration syntax and active targets
promtool check config /etc/prometheus/prometheus.yml
curl -s http://127.0.0.1:9090/api/v1/targets | jq '.data.activeTargets[] | {job: .labels.job, health: .health}'
```

Related chapters: [Systemd via Nix](../03-nixos-host/07-systemd-via-nix.md) covers unit sandboxing and `OnFailure` hooks, and [Firewall discipline](05-firewall-discipline.md) covers interface-scoped access control.
