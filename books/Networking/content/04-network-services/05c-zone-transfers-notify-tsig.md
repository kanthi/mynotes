---
title: 'Zone Transfers: AXFR, IXFR, NOTIFY and TSIG'
---

# Zone Transfers: AXFR, IXFR, NOTIFY and TSIG

Authoritative DNS availability depends on serving identical zone data from multiple geographically and topologically diverse nameservers. Zone replication uses a **primary/secondary** model: edits happen on the primary (often a hidden/stealth primary behind a firewall), and secondaries pull updates using **AXFR** (full transfer) or **IXFR** (incremental transfer), triggered immediately by **NOTIFY** and authenticated with **TSIG** or **XFR-over-TLS (XoT)**.

## SOA Timers and Serial Arithmetic

Every zone's `SOA` (Start of Authority) record defines the replication state machine:

```text
example.com.  3600  IN  SOA  ns1.example.com. hostmaster.example.com. (
                             2026120401 ; Serial (YYYYMMDDnn)
                             3600       ; Refresh (check primary every 1h)
                             900        ; Retry (retry failed refresh every 15m)
                             1209600    ; Expire (stop serving zone after 14d outage)
                             300 )      ; Minimum (negative cache TTL cap)
```

Secondaries compare their local `Serial` against the primary's `Serial` using **32-bit serial number arithmetic** (RFC 1982). A serial $S_2$ is considered newer than $S_1$ if $0 < (S_2 - S_1) \pmod{2^{32}} < 2^{31}$. If you accidentally set a serial to a huge value (for example `20261204010` which overflows $2^{32}-1$ or jumps ahead of your standard `YYYYMMDDnn` scheme), secondaries will refuse to update until you perform a two-step wraparound reset.

> [!CAUTION]
> If a primary becomes unreachable for longer than the `Expire` interval (e.g., `1209600` seconds = 14 days), secondaries stop serving the zone and begin returning `SERVFAIL` or `REFUSED` for every record in that zone. Set `Expire` to at least 1–4 weeks for critical domains and monitor `SOA` serial lag across all secondaries.

## AXFR: Full Zone Transfer (RFC 5936)

`AXFR` transfers the entire contents of a zone over **TCP port 53**. Each DNS message is framed with a 2-byte big-endian length prefix.

1. The secondary opens a TCP connection to the primary and sends a DNS query with `QTYPE=AXFR` (`252`).
2. The primary streams one or more DNS response messages containing all resource records in the zone (including `DNSKEY`, `RRSIG`, and `NSEC`/`NSEC3` if DNSSEC-signed).
3. The transfer **starts with the apex `SOA` record** and **ends with a duplicate apex `SOA` record**. The secondary treats the transfer as atomic: it discards the entire batch if the TCP stream drops before the closing `SOA` arrives.

For large zones (millions of records), `AXFR` consumes substantial bandwidth and CPU on every edit, which is why incremental transfers exist.

## IXFR: Incremental Zone Transfer (RFC 1995)

`IXFR` (`QTYPE=251`) transfers only the records added or removed since the secondary's current serial:

1. The secondary sends an `IXFR` query over TCP and places its **current `SOA` record** in the **Authority section**.
2. The primary consults its zone journal and responds with a sequence of delta blocks:
   - Current (new) `SOA` (indicates start of IXFR stream)
   - `[Old SOA, deleted RRs..., New SOA, added RRs...]` (one or more sequential version diffs)
   - Current (new) `SOA` (closes the transaction)
3. If the primary does not have journal history back to the secondary's serial—or if the cumulative diff is larger than the full zone—the primary automatically falls back to sending a full `AXFR`-style response (new `SOA`, all zone RRs, new `SOA`).

> [!NOTE]
> Always run `IXFR` over TCP. Although RFC 1995 permits single-packet UDP `IXFR`, UDP `IXFR` is vulnerable to source-IP spoofing and silent truncation; modern servers disable or discourage UDP `IXFR`.

## NOTIFY: Push-Driven Convergence (RFC 1996)

Relying solely on the `SOA Refresh` timer leaves secondaries stale for minutes or hours after a DNS change (breaking ACME `DNS-01` validation or failover updates). `NOTIFY` fixes this:

1. Whenever the primary's zone serial increments, it sends a DNS `NOTIFY` message (`Opcode=4`, `AA=1`, `QTYPE=SOA`) over UDP (or TCP) to every secondary listed in the zone's `NS` records plus any explicit `also-notify` targets (essential for **hidden primary** setups where the primary is not listed in the public `NS` set).
2. The secondary replies to acknowledge the `NOTIFY`, immediately queries the primary's `SOA` serial, and initiates `IXFR`/`AXFR` if the serial has advanced.

## TSIG: Symmetric Authentication (RFC 8945)

IP-based access control lists (`allow-transfer`) are weak on multi-tenant networks and useless against IP spoofing on UDP `NOTIFY` packets. **TSIG** (Transaction Signature) authenticates both zone transfers and `NOTIFY` messages using a shared secret HMAC (`hmac-sha256` or `hmac-sha512`).

A TSIG-signed message appends a `TSIG` resource record (`RRTYPE 250`) to the **Additional section**. The HMAC covers:

- The entire DNS message (header, question, answers, authority, additional prior to TSIG)
- The TSIG key name, algorithm name, and 48-bit **Time Signed** (Unix epoch seconds)
- The **Fudge** window (default `300` seconds)

Because Time Signed is included in the MAC, TSIG prevents replay attacks—provided both primary and secondary clocks are synchronized within the `Fudge` window.

### Production Configuration: Knot DNS and BIND 9

In **Knot DNS** (`/etc/knot/knot.conf`), a hidden primary pushes `NOTIFY` and serves `IXFR`/`AXFR` authenticated by `hmac-sha256`:

```yaml
key:
  - id: xfr-primary-sec1
    algorithm: hmac-sha256
    secret: "base64-encoded-256-bit-secret=="

remote:
  - id: secondary-1
    address: 198.51.100.20@53
    key: xfr-primary-sec1

acl:
  - id: acl-sec1
    address: 198.51.100.20
    key: xfr-primary-sec1
    action: transfer

zone:
  - domain: example.com
    file: "example.com.zone"
    notify: secondary-1
    acl: acl-sec1
```

In **BIND 9** (`/etc/bind/named.conf`), the equivalent secondary pulls from the primary using the same TSIG key:

```text
key "xfr-primary-sec1" {
    algorithm hmac-sha256;
    secret "base64-encoded-256-bit-secret==";
};

zone "example.com" {
    type secondary;
    file "/var/cache/bind/db.example.com";
    primaries { 203.0.113.10 key "xfr-primary-sec1"; };
    allow-notify { 203.0.113.10 key "xfr-primary-sec1"; };
};
```

## XFR-over-TLS (XoT, RFC 9103)

TSIG authenticates zone transfers, but it does **not** encrypt them: any passive observer on the WAN path between primary and secondary can read the entire zone file during `AXFR` or `IXFR`. **XoT** (RFC 9103) wraps `AXFR` and `IXFR` inside TLS 1.3 on **TCP port 853**, providing confidentiality and mutual-TLS (or TLS + TSIG) authentication. Modern servers (Knot DNS, BIND 9.18+, NSD 4.6+) support XoT natively:

```yaml
# Knot DNS secondary pulling over TLS 1.3 (port 853)
remote:
  - id: hidden-primary-xot
    address: 203.0.113.10@853
    tls: on
    cert-hostname: "primary.example.net"
```

## Verification and Failure Modes

Test zone transfers and TSIG authentication from the command line using `dig` or `kdig`:

```bash
# Test AXFR with TSIG
dig @203.0.113.10 example.com AXFR -y hmac-sha256:xfr-primary-sec1:base64-encoded-256-bit-secret==

# Test IXFR starting from serial 2026120400
dig @203.0.113.10 example.com IXFR=2026120400 -y hmac-sha256:xfr-primary-sec1:base64-encoded-256-bit-secret==

# Test XFR-over-TLS (XoT) with kdig
kdig @203.0.113.10 +tls +tls-hostname=primary.example.net example.com AXFR
```

| Error / Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `TSIG` `BADTIME` (RCODE 18) | Clock skew between primary and secondary exceeds the 300s `Fudge` window. | Restore NTP/NTS clock synchronization on both hosts (see [NTS for NTP](03c-nts-for-ntp.md)). |
| `TSIG` `BADKEY` / `BADSIG` (17 / 16) | Key name, algorithm, or base64 secret mismatch. | Verify identical key ID and secret; rotate keys with dual-key overlap before retiring the old key. |
| `Transfer failed` / `REFUSED` | Secondary IP or TSIG key missing from primary's `allow-transfer` / `acl`, or TCP/53 blocked by firewall. | Permit TCP port 53 (or 853 for XoT) in firewalls and verify ACL match. |
| Secondary stays stale after edit | `NOTIFY` blocked or missing `also-notify` for stealth/anycast secondaries. | Add `also-notify` for every secondary unicast management IP; verify UDP/TCP 53 outbound from primary. |
| `IXFR` storm after primary restart | Primary journal truncated or lost; every secondary falls back to full `AXFR` simultaneously. | Persist zone journals on disk and stagger secondary `Refresh` / transfer concurrency limits. |

## Related Chapters

- [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) — separation of authoritative servers and recursive caches.
- [NTS for NTP](03c-nts-for-ntp.md) — authenticated clock synchronization required for TSIG `Fudge` windows.
- [Anycast Services and DNS](19-anycast-services-and-dns.md) — why anycast secondaries pull from a unicast hidden primary.
