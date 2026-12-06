---
title: Monitoring and Alerting Scripts
---

# Monitoring and Alerting Scripts

## Small scripts as an operator's first dashboard

Before reaching for a monitoring platform, I can collect a useful incident snapshot with a few dependable system tools. A compact report should record host identity and uptime, CPU and memory pressure, filesystem capacity, busy processes, listening sockets, and recent authentication failures. Keeping these checks together makes the first pass repeatable, but it does not replace history, alerting, or a proper metrics system.

I keep such a script read-only, tolerate tools that are absent, and label each section with a timestamp. I also avoid printing environment variables or process arguments indiscriminately: they can contain credentials. For repeated checks, emit stable key-value output so it can be parsed later, and send failures to stderr rather than hiding them.

## Automate the repetitive shell work safely

Tiny helpers are useful for creating project skeletons, sorting downloads, rotating backups, or reporting disk usage. I make destructive actions opt-in, quote every path, handle spaces, and test against a temporary directory before pointing a script at real data. A backup helper should retain more than one generation and report what it removed; a successful `cp` alone does not prove that a backup can be restored.

For reusable scripts, I use strict mode only after understanding its effects, check required commands up front, and make repeated runs safe. Small, explicit scripts are easier to audit than a large general-purpose framework when the task is narrow.

Further examples and source inspiration are collected in [small Linux operator scripts](https://meetcyber.net/5-tiny-linux-bash-scripts-that-tell-you-more-about-the-system-than-50-commands-3f63617960ba) and [repeatable Bash helpers](https://meetcyber.net/8-bash-automation-scripts-that-you-need-to-know-right-now-18b6714db082).

Automating webhook notifications to Slack / Discord on incident detection:

```bash
send_alert() {
    local msg="$1"
    curl -s -X POST -H 'Content-type: application/json' \
        --data "{\"text\":\"$msg\"}" "$SLACK_WEBHOOK_URL"
}
```

## Collecting Redis memory metrics over SSH

A fleet check can query `INFO MEMORY` on each Redis node and normalize fields such as `used_memory`, `used_memory_peak`, `maxmemory`, and `total_system_memory`. Keep a host inventory separate from the script, use SSH keys or managed identity, and supply Redis credentials through a protected secret mechanism rather than embedding passwords in the script or command line. Record per-host success and failure independently so an unreachable node does not hide results from healthy nodes. Schedule the read-only collector with a timer or CI job, set connection timeouts, and treat its output as telemetry rather than an alerting system until thresholds and historical baselines are defined. Source: [multi-node Redis memory collection with SSH](https://blog.stackademic.com/automated-redis-memory-monitoring-via-ssh-production-ready-bash-solution-ee9a4e9d8e50).
