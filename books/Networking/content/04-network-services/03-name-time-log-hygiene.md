---
title: Name, Time, and Log Hygiene
---

# Name, Time, and Log Hygiene

DNS, time synchronization, and centralized logging are the three quiet dependencies beneath every distributed system. When name resolution stalls, microservices fail health checks even though the network is healthy. When clocks drift, TLS validation, Kerberos/OIDC tokens, and database consensus break. When logs lack UTC timestamps, structured fields, or reliable transport, incident response turns into guesswork.

Maintaining strict hygiene across naming, time, and logging prevents cascading outages and ensures every host in a fleet can be correlated during an incident.

## Name Hygiene: Predictable Resolution and Reverse Parity

### Canonical Hostnames and Search Domain Hazards

Every production host should have a deterministic Fully Qualified Domain Name (FQDN) reflecting its role, environment, and location (for example, `edge-gw-01.iad1.prod.example.internal`), while the kernel hostname (`hostnamectl hostname`) matches either the short name or the FQDN consistently across the fleet.

Avoid long `search` lists in `/etc/resolv.conf`. Each search suffix multiplies DNS queries for every unresolved name—and in Kubernetes clusters with the default `ndots:5`, looking up an external domain like `api.example.com` (1 dot, fewer than 5) triggers a full sweep of `<name>.<namespace>.svc.cluster.local`, `<name>.svc.cluster.local`, `<name>.cluster.local`, and cloud search domains before ever querying `api.example.com.` as an FQDN.

> [!TIP]
> Always terminate explicit external domains in configuration files and scripts with a trailing dot (`api.example.com.`) or lower `options ndots:2` in pod/host `resolv.conf` to eliminate unnecessary search-path amplification.

### Forward-Confirmed Reverse DNS (FCrDNS)

For every infrastructure IP (routers, load balancers, mail relays, bastion hosts, and monitoring collectors), maintain matching `A`/`AAAA` and `PTR` records:
- Forward lookup: `edge-gw-01.iad1.prod.example.internal` -> `192.0.2.10`
- Reverse lookup: `10.2.0.192.in-addr.arpa` -> `edge-gw-01.iad1.prod.example.internal`

Router `traceroute`, `tcpdump`, SSH `UseDNS`, and TLS/SMTP anti-abuse checks rely on `PTR` records. Missing or stale reverse records slow interactive diagnostics (waiting on reverse-DNS timeouts) and confuse incident timelines.

### Local Stub Resolvers and `/etc/hosts` Discipline

Keep `/etc/hosts` minimal (`127.0.0.1 localhost`, `::1 localhost`, and the host's own primary IP/FQDN if required during early boot before DNS is reachable). Never distribute fleet-wide host tables via `/etc/hosts`; stale overrides silently bypass DNS failover and split-horizon updates.

Run a local caching stub resolver (`systemd-resolved` or `unbound`) on Linux hosts so repeated lookups hit loopback (`127.0.0.53` or `127.0.0.1`) with sub-millisecond latency and respect negative-caching TTLs (`SOA` minimum).

```bash
# Inspect active stub resolver configuration, upstream servers, and cache stats
resolvectl status
resolvectl statistics
```

## Time Hygiene: Monotonic Synchronization with `chrony`

### Why Clock Accuracy Matters

Distributed systems rely on two distinct clocks:
- **`CLOCK_MONOTONIC`**: Always moves forward at a steady rate; used for timeouts, RTT measurements, and lease timers.
- **`CLOCK_REALTIME` (Wall Clock)**: Synchronized to UTC; used for TLS certificate validity (`NotBefore`/`NotAfter`), JWT/OIDC expiration, Kerberos tickets (typically 5-minute max skew), distributed database timestamps, and log correlation.

If wall-clock time **steps backward** on a running node, databases, certificate caches, and cron schedulers can skip jobs, violate lease invariants, or duplicate transactions.

### Production `chrony` Configuration

Modern Linux distributions (RHEL 9/10, Ubuntu 24.04+, Debian 12+, NixOS) use **`chrony`** (`chronyd`) instead of legacy `ntpd`. `chrony` converges faster after boot, handles intermittent connectivity, and disciplines the kernel clock with sub-millisecond accuracy on local networks.

A hardened `/etc/chrony/chrony.conf` for production servers:

```text
# /etc/chrony/chrony.conf
# Use at least 4 independent upstream sources to detect falsetickers
pool time.cloudflare.com iburst nts
server ntp1.example.internal iburst prefer
server ntp2.example.internal iburst

# Persist drift rate across reboots
driftfile /var/lib/chrony/chrony.drift
ntsdumpdir /var/lib/chrony

# Step clock ONLY during the first 3 updates if offset > 1.0s (boot recovery)
# After boot, always slew smoothly so wall time never jumps backward
makestep 1.0 3

# Sync hardware RTC every 11 minutes
rtcsync

# Slew leap seconds smoothly over ~2000s instead of inserting a 23:59:60 step
leapsecmode slew
```

> [!WARNING]
> Never mix leap-second handling modes across servers in the same cluster. If half of a fleet steps a leap second (`leapsecmode system`) while the other half slews (`leapsecmode slew`), nodes temporarily disagree by up to 1 second, breaking tight distributed locks and financial/telemetry ordering.

### Verifying Sync Health

Check offset, stratum, and source selection with `chronyc`:

```bash
chronyc tracking
chronyc sources -v
```

Healthy production output shows `System time` offset within a few milliseconds (or microseconds on a local LAN), `Leap status : Normal`, and an active `*` (selected) source alongside `+` (combined) peers. If `chronyc sources` shows `?` (unreachable) or `x` (falseticker), check UDP port `123` (and TCP `4460` if using NTS) in `nftables` or upstream ACLs.

## Log Hygiene: UTC, Structure, and Reliable Transport

### Mandatory UTC and ISO-8601 Timestamps

Every host, router, switch, and container must emit logs in **UTC** with RFC 3339 / ISO-8601 timestamps including sub-second precision and explicit `Z` offset (for example, `2026-12-04T08:15:42.193841Z`). Local timezones and Daylight Saving Time (DST) transitions create ambiguous or overlapping timestamps during incident reconstruction.

### Structured Syslog (RFC 5424) and Reliable Transport

Legacy BSD syslog (RFC 3164) over UDP port `514` has three fatal flaws in production:
1. No year or timezone in the default timestamp (`Dec  4 08:15:42`).
2. Unencrypted cleartext over the wire.
3. Silent packet loss under burst load (UDP `514` drops frames when receiver socket buffers fill during an outage—precisely when you need logs most).

Production logging pipelines use:
- **`systemd-journald`** locally with persistent storage and bounded disk usage (`/etc/systemd/journald.conf`).
- **TCP + TLS (RFC 5425, port `6514`) or RELP** (Reliable Event Logging Protocol) in `rsyslog` / `vector` / `fluent-bit` for shipping to central collectors, with disk-assisted queues so temporary collector outages buffer safely on local SSD.

```text
# /etc/systemd/journald.conf.d/90-hygiene.conf
[Journal]
Storage=persistent
SystemMaxUse=2G
MaxFileSec=1week
RateLimitIntervalSec=30s
RateLimitBurst=10000
```

> [!CAUTION]
> Default `journald` rate limits (`10000` messages per `30s` or lower on older distros) can suppress critical kernel or firewall drop logs during a packet flood. Tune `RateLimitBurst` thoughtfully and never disable rate limiting entirely without bounding `SystemMaxUse`, or a tight crash loop can fill `/var/log`.

### Validating Log Shipping End-to-End

Test syslog delivery and timestamp format directly from a host:

```bash
logger --rfc5424 -t net-audit -p local0.info "healthcheck host=$(hostname -f) utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
journalctl -t net-audit -n 5 -o short-iso-precise
```

## Failure Modes and Operational Traps

- **DNS Resolution Stalls Blocking Logging**: Configuring `rsyslog` or `sshd` to resolve client IPs synchronously in the logging path stalls application threads whenever DNS is unreachable. Disable reverse lookups in log daemons and resolve IPs asynchronously in the SIEM/collector tier.
- **Unmonitored NTP Drift**: A host whose `chronyd` silently died weeks ago continues serving traffic until its clock drifts past the 5-minute OIDC/Kerberos tolerance or TLS `NotBefore` window. Alert on `abs(chrony_system_time_offset_seconds) > 0.05` and `chrony_stratum > 4`.
- **Log Disk Exhaustion**: Unbounded `rsyslog` disk queues or unrotated `/var/log/syslog` files fill root filesystems, halting `sshd`, `journald`, and container runtimes simultaneously. Always place `/var/log` on a dedicated volume or enforce strict `SystemMaxUse` and `logrotate` size caps.
