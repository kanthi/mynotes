# Lesson 45 — SNMP and Syslog

## Why this matters on the exam

You cannot troubleshoot or monitor a network you cannot observe. CCNA tests **SNMPv2c vs. SNMPv3** (`authPriv`), MIB/OIDs, polling vs. traps, **Syslog severity levels 0–7**, logging destinations, and why **NTP** time sync is mandatory for logs.

## SNMP: questions and reports

**SNMP (Simple Network Management Protocol)** monitors device health (CPU, memory, interface utilization, fan/power status) via a hierarchical tree of identifiers called **MIBs (Management Information Bases)** and **OIDs**:
- **Polling (`GET` / `GETNEXT`, UDP 161):** NMS server periodically queries the switch agent.
- **Traps (`UDP 162`):** Unsolicited event push from switch → NMS (fire-and-forget, unacknowledged).
- **Informs (`UDP 162`):** Reliable traps—NMS replies with an ACK so critical alerts aren't lost.

### Versions

| Version | Authentication | Encryption | Security Verdict |
|---|---|---|---|
| **SNMPv1 / v2c** | Plaintext **community string** (`RO` / `RW`) | **None** | Legacy / insecure (avoid `RW` completely!) |
| **SNMPv3 `noAuthNoPriv`** | Username only | None | Weak |
| **SNMPv3 `authNoPriv`** | SHA/MD5 hash | None | Integrity only |
| **SNMPv3 `authPriv`** | **SHA authentication** | **AES encryption** | **Production standard** |

## Syslog: the diary of the device

**Syslog (UDP 514)** records structured, timestamped event messages from IOS XE devices.

### Read a message
```text
*Dec 28 14:22:10.415: %LINK-3-UPDOWN: Interface GigabitEthernet0/1, changed state to down
```
- **`*Dec 28 14:22:10.415`:** Timestamp (`*` prefix warns the clock is **not** NTP-synced!).
- **`LINK`:** Facility (subsystem).
- **`3`:** Severity level (`Error`).
- **`UPDOWN`:** Mnemonic.
- **Message text:** Exact interface and state change.

### The eight levels

Memorize **0–7** (lower number = more severe! Mnemonic: **"Every Awesome Cisco Engineer Will Need Icecream Daily"**):

| Level | Keyword | Meaning |
|---|---|---|
| `0` | **Emergencies** | System unusable |
| `1` | **Alerts** | Immediate action needed |
| `2` | **Critical** | Critical hardware/system condition |
| `3` | **Errors** | Error conditions (e.g., interface down) |
| `4` | **Warnings** | Warning conditions (e.g., native VLAN mismatch) |
| `5` | **Notifications** | Normal but significant (e.g., `lineproto up/down`, config change) |
| `6` | **Informational** | Informational messages (e.g., ACL `log` hits) |
| `7` | **Debugging** | `debug` output (high CPU—never leave on!) |

Setting `logging trap warnings` (level 4) sends levels **0, 1, 2, 3, and 4** (all levels numerically $\le$ the configured level!).

### Four destinations
1. **Console** (`logging console`) — local serial port.
2. **VTY / Terminal** (`terminal monitor`) — current SSH session (off by default on SSH!).
3. **Internal RAM Buffer** (`logging buffered 64000 informational`) — viewed via `show logging` (lost on reboot!).
4. **External Syslog Server** (`logging host 10.10.30.25`, `logging trap informational`) — persistent central archive.

### Worked example
```cisco
HQ-R1(config)# service timestamps log datetime msec
HQ-R1(config)# logging host 10.10.30.25
HQ-R1(config)# logging trap informational
HQ-R1(config)# logging buffered 32768
```

## The right time

Logs from `HQ-R1`, `HQ-DIST1`, and `BR1-R1` are useless during an outage if their clocks disagree by 12 minutes! Always configure **NTP (UDP 123)** on every device:
```cisco
HQ-R1(config)# ntp server 10.10.30.10
HQ-R1# show ntp status
HQ-R1# show ntp associations
```
Lower **stratum** (`1` = atomic/GPS clock, `2` = synced to stratum 1, max `15`, `16` = unsynchronized) means closer to the authoritative clock source.

## Which tool for what?

- **SNMP:** Continuous numeric metrics, graphing bandwidth/CPU trends, and hardware health polling.
- **Syslog:** Human-readable event timelines, config changes, interface flaps, and security/ACL hits.

### Use case: the fan that failed on Friday

`HQ-DIST1`'s Chassis Fan 2 fails Friday night. An **SNMPv3 trap** immediately turns the NOC dashboard red, and **Syslog** logs `%ENV_MON-2-FAN_FAIL` (Severity 2 — Critical) with an NTP-synchronized timestamp—letting NetCo swap the fan module Monday morning before the switch overheats.

## Summary

Pair SNMPv3 (`authPriv`) for metrics/health alerts with NTP-synchronized Syslog (levels 0–7) sent to a central server for forensic timelines.

## Key Takeaways

- **SNMPv3 `authPriv`** provides both authentication (SHA) and encryption (AES).
- Syslog levels **0–7** (0 = Emergency most severe, 7 = Debugging least severe); configuring level `N` logs **0 through `N`**.
- **NTP (UDP 123)** keeps timestamps aligned across devices (`*` before a log timestamp means unsynchronized!).

## Exercise

### Exercise 45 — Read the log of an incident

1. In Packet Tracer, connect `HQ-R1` to a `Server (10.10.30.25)` with **Syslog** and **NTP** services enabled.
2. Configure `HQ-R1` with `ntp server 10.10.30.25`, `service timestamps log datetime msec`, `logging host 10.10.30.25`, and `logging trap informational`.
3. Shut down and re-enable `G0/0`, then inspect the received logs on the Server's **Syslog** tab and verify `show ntp status` and `show logging` on `HQ-R1`.

## Quiz

### Quiz 45 — SNMP and syslog

1. Which SNMPv3 security level provides **both authentication and encryption**?
   - A. `noAuthNoPriv`
   - B. `authNoPriv`
   - C. `authPriv`
   - D. `community-ro`
2. If you configure `logging trap 4` (`warnings`), which Syslog severity levels are sent to the Syslog server?
   - A. Only level 4
   - B. Levels 4, 5, 6, and 7
   - C. Levels 0, 1, 2, 3, and 4
   - D. All levels 0 through 7
3. What does a leading asterisk (`*`) before a Syslog timestamp (`*Dec 28 14:22:10`) indicate on Cisco IOS XE?
   - A. The message is Severity 0 (Emergency)
   - B. The device's clock is not synchronized with NTP
   - C. The log was encrypted via TLS
   - D. The log buffer is full
4. How does an SNMP **Inform** differ from an SNMP **Trap**?
   - A. Informs use TCP 22
   - B. Informs require an acknowledgement (ACK) from the NMS, whereas Traps are unacknowledged
   - C. Traps are encrypted by default in SNMPv2c
   - D. Informs only poll CPU counters

### Quiz 45 — Answer key and explanations

1. **C** — `authPriv` = Authentication (integrity) + Privacy (AES encryption).
2. **C** — Syslog captures the configured level and every **more severe** (numerically lower) level (`0–4`).
3. **B** — `*` means unsynchronized clock; `.` means previously synced but lost; no prefix means NTP-synced.
4. **B** — SNMP Informs expect an NMS response and retry if unacknowledged, improving alert reliability over UDP 162.
