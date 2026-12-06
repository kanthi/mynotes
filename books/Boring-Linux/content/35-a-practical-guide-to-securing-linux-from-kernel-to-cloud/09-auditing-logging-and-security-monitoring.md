---
title: 'Chapter 9: Auditing, Logging, and Security Monitoring'
---

# Chapter 9: Auditing, Logging, and Security Monitoring

Preventative security controls—such as firewalls, file permissions, and Mandatory Access Control—are essential, but they are incomplete without visibility. An adversary operating inside an unmonitored infrastructure will systematically probe for misconfigurations, test privilege escalation vectors, and establish persistence completely unnoticed.

Security monitoring transforms an opaque Linux system into a transparent, auditable environment. This chapter covers the logging and auditing architecture: system logging with `journald` and `rsyslog`, the kernel-level Linux Audit framework (`auditd`), remote log shipping over TLS, File Integrity Monitoring (FIM), host-based intrusion detection, automated compliance scanning with OpenSCAP, and Security Information and Event Management (SIEM) integration.

## System Logging with Journald and Rsyslog

Linux logging is orchestrated through a partnership between `systemd-journald` and traditional syslog daemons (such as `rsyslog` or `syslog-ng`).

```
┌────────────────────────────────────────────────────────────────────────┐
│                        LINUX LOGGING ARCHITECTURE                      │
│                                                                        │
│   Applications / Kernel / Daemons                                      │
│          │                                                             │
│          ▼ /dev/log & /run/systemd/journal/socket                      │
│   systemd-journald (Binary, indexed, structured storage)               │
│          │                                                             │
│          ├─► Query locally via: journalctl                             │
│          │                                                             │
│          ▼ ForwardToSyslog = yes                                       │
│   rsyslog (Rule filtering, plain text formatting)                      │
│          │                                                             │
│          ├─► Local text logs: /var/log/auth.log, /var/log/syslog       │
│          │                                                             │
│          ▼ Remote Encrypted Forwarding (TLS / RELP)                    │
│   Central SIEM / Log Cluster (Elasticsearch, Graylog, Splunk)          │
└────────────────────────────────────────────────────────────────────────┘
```

### Hardening `systemd-journald`
Configure `/etc/systemd/journald.conf` to enforce persistent, tamper-resistant logging with rate-limit protections:

```ini
# /etc/systemd/journald.conf
[Journal]
Storage=persistent
Compress=yes
Seal=yes
RateLimitIntervalSec=30s
RateLimitBurst=10000
MaxRetentionSec=1month
MaxFileSec=1day
```

- `Seal=yes`: Enables Forward Secure Sealing (FSS), utilizing cryptographic keys to ensure that an attacker who subsequently achieves root access cannot retroactively alter or delete past log entries without detection.

### Forwarding Logs Over TLS with Rsyslog
Plaintext syslog over UDP port 514 is unauthenticated and easily intercepted or spoofed. Configure `rsyslog` to transmit logs over an encrypted mutual-TLS channel in `/etc/rsyslog.d/60-remote-tls.conf`:

```ini
# /etc/rsyslog.d/60-remote-tls.conf
# Certificate and TLS parameters
global(
    DefaultNetstreamDriver="gtls"
    DefaultNetstreamDriverCAFile="/etc/ssl/certs/ca-corp.crt"
    DefaultNetstreamDriverCertFile="/etc/ssl/certs/host.crt"
    DefaultNetstreamDriverKeyFile="/etc/ssl/private/host.key"
)

# Forward all auth and authpriv events to remote SIEM
auth,authpriv.* action(
    type="omfwd"
    target="siem-collector.corp.internal"
    port="6514"
    protocol="tcp"
    StreamDriver="gtls"
    StreamDriverMode="1"
    StreamDriverAuthMode="x509/name"
    StreamDriverPermittedPeers="siem-collector.corp.internal"
)
```

## Linux Audit Framework and Auditd

While `journald` captures application-level output, the **Linux Audit Framework** operates directly inside the kernel, intercepting system calls before they return to userspace. It provides an incontrovertible record of file modifications, privilege transitions, and system executions.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        KERNEL AUDIT ARCHITECTURE                       │
│                                                                        │
│   Userspace Syscall: unlink("/etc/passwd")                             │
│          │                                                             │
│          ▼                                                             │
│   Kernel Syscall Dispatcher ──► Kernel Audit Subsystem (kauditd)       │
│                                           │ Evaluates /etc/audit/rules │
│                                           ▼ Matches Rule               │
│                                 Netlink Socket (NETLINK_AUDIT)         │
│                                           │                            │
│                                           ▼                            │
│                                 auditd Userspace Daemon                │
│                                           │                            │
│                                           ▼ Writes to:                 │
│                                 /var/log/audit/audit.log               │
└────────────────────────────────────────────────────────────────────────┘
```

### Hardened Production Audit Rules
Place audit rules in `/etc/audit/rules.d/audit.rules`. Group rules by function and tag them with distinct `-k` keys for fast querying:

```ini
# /etc/audit/rules.d/audit.rules

# 1. Self-Defense: Monitor audit configuration and tools
-w /etc/audit/ -p wa -k audit_config
-w /etc/libaudit.conf -p wa -k audit_config
-w /sbin/auditctl -p x -k audit_tools
-w /sbin/auditd -p x -k audit_tools

# 2. Monitor Identity, Authentication, and Passwords
-w /etc/passwd -p wa -k identity
-w /etc/shadow -p wa -k identity
-w /etc/group -p wa -k identity
-w /etc/security/ -p wa -k identity
-w /etc/pam.d/ -p wa -k pam_config

# 3. Monitor Sudo and Privilege Escalation
-w /etc/sudoers -p wa -k sudo_config
-w /etc/sudoers.d/ -p wa -k sudo_config
-w /var/log/sudo.log -p wa -k sudo_actions

# 4. Monitor System Initialization and Systemd Units
-w /etc/systemd/ -p wa -k systemd_units
-w /lib/systemd/system/ -p wa -k systemd_units

# 5. Monitor Network Configuration
-w /etc/network/ -p wa -k network_config
-w /etc/netplan/ -p wa -k network_config
-w /etc/resolv.conf -p wa -k network_config

# 6. Capture Unauthorized File Access Failures (EACCES and EPERM)
-a always,exit -F arch=b64 -S open,openat,creat,truncate -F exit=-EACCES -k access_denied
-a always,exit -F arch=b64 -S open,openat,creat,truncate -F exit=-EPERM -k access_denied

# 7. Make Configuration Immutable (Must be the final rule in the file!)
-e 2
```

- `-e 2`: Locks the audit configuration. Once set, rules cannot be modified, cleared, or disabled without a complete system reboot.

Load rules and test:
```bash
sudo augenrules --load
sudo auditctl -s    # View status
```

### Searching Audit Events with `ausearch` and `aureport`
```bash
# Search for identity modifications
sudo ausearch -k identity -ts today

# Search for failed access denials
sudo ausearch -k access_denied -ts recent

# Generate summary report of authentication attempts
sudo aureport -au --summary
```

## File Integrity Monitoring

File Integrity Monitoring (FIM) detects unauthorized file additions, deletions, and modifications across the system.

### AIDE Scheduled Verification
As introduced in Chapter 3, AIDE builds a cryptographic inventory of system files. Automate daily scans and alert on unexpected diffs via systemd timer:

```ini
# /etc/systemd/system/aide-check.service
[Unit]
Description=AIDE File Integrity Check

[Service]
Type=oneshot
ExecStart=/usr/bin/aide --check
```

## Intrusion Detection and Malware Scanning

1. **Host-Based Intrusion Detection (HIDS) with Wazuh / OSSEC**: Wazuh collects system logs, correlates audit events against signature rules, checks for rootkit presence, and detects brute-force attacks in real time.
2. **Rootkit Hunting with `rkhunter` and `chkrootkit`**:
   ```bash
   sudo apt install -y rkhunter
   sudo rkhunter --update
   sudo rkhunter --propupd    # Baseline system properties
   sudo rkhunter --check --skip-keypress
   ```

## Vulnerability and Compliance Scanning

Automated compliance tools verify that thousands of hardening controls match authoritative benchmarks.

### OpenSCAP Command-Line Auditing
The National Institute of Standards and Technology (NIST) maintains SCAP standards. Use `oscap` to audit systems against CIS or DISA STIG benchmarks:

```bash
sudo apt install -y libopenscap8 scap-security-guide

# Evaluate the host against the CIS Ubuntu Level 2 Server profile
sudo oscap xccdf eval \
  --profile xccdf_org.ssgproject.content_profile_cis_level2_server \
  --results-arf /var/log/compliance/report-arf.xml \
  --report /var/log/compliance/report.html \
  /usr/share/xml/scap/ssg/content/ssg-ubuntu2404-ds.xml
```

The resulting HTML report gives a clear compliance score and detailed remediation scripts for failed rules.

## SIEM Integration and Alerting

Centralizing logs into a SIEM (Elasticsearch, OpenSearch, Splunk, or cloud-native tools like AWS CloudWatch and GCP Cloud Logging) allows security operations centers (SOCs) to trigger immediate alerts on critical signals:

- **Audit Key Alerts**: Any event matching `-k audit_tools` or `-k identity` triggers an urgent P1 notification.
- **Root Login Alerts**: Any SSH or console session initiated as UID 0 generates an instant security notice.
- **Rapid Auth Failures**: More than 10 failed logins within 60 seconds from a single IP triggers automated IP blocking via `fail2ban` or `nftables` dynamic sets.

## Audit paths that can cross privilege boundaries

A defensive privilege review should inventory more than users and groups. Check the ownership and write permissions of service files and parent directories, review `sudo` rules, find setuid/setgid programs and file capabilities, inspect scheduled jobs and systemd units, and verify that privileged services do not inherit unsafe `PATH` or writable configuration. Confirm that containers and namespaces do not grant broader host access than intended, and compare kernel and package versions against the supported security baseline. Prioritize findings by whether an untrusted account can influence code or configuration that a privileged process consumes. The [Linux privilege review notes](https://medium.com/@0xSilent/linux-privilege-escalation-notes-techniques-full-operator-guide-e03faf0a30a9) provide a checklist of common audit areas; use them to harden systems you administer.

## Build a repeatable host audit from evidence

A useful host review records listening sockets, running services, recent authentication events, privileged file metadata, scheduled work, firewall state, package updates, and backup status. Compare those observations with an expected baseline and investigate changes rather than treating a single command as proof that a host is compromised. `auditd` can record selected security-relevant system calls and file changes; keep the rule set focused, protect the logs from the host being audited, and test retention before relying on it during an incident. Review successful as well as failed logins, because an unusual valid session can matter more than a high count of blocked attempts.

Sources for these operational checks include the [Linux auditd walkthrough](https://medium.com/@bektiaw/auditd-more-than-just-logs-know-who-did-what-on-linux-b0e255fc51e9), [server audit checklist](https://medium.com/@bektiaw/auditing-a-linux-server-what-i-check-before-i-trust-it-649d2ecf1ebd), [SSH log review](https://medium.com/@bornaly/what-my-ssh-logs-look-like-after-30-days-on-a-public-linux-server-5fcdf5188973), and [monitoring secure authentication logs](https://medium.com/@bornaly/why-i-monitor-var-log-secure-and-why-most-admins-dont-3a362b1ad415).


A security review can also check for unexpected login history and listening services. Commands such as `last`, `lastb` when supported, `ss -lntup`, and the distribution's journal or authentication log are useful for gathering evidence, but establish normal activity first. The [SSH hardening walkthrough](https://freedium-mirror.cfd/ashishnoob.medium.com/9-ssh-hardening-tricks-that-stopped-50-000-attack-attempts-on-my-server-6499b7b756bf) and [server security checklist](https://freedium-mirror.cfd/medium.com/@bornaly/linux-security-habit-3-the-one-command-that-exposes-a-hacker-before-they-use-your-server-c833691ec54b) provide examples of these checks.

## Establish and protect a file-integrity baseline

AIDE compares selected files with a stored database of attributes and checksums. Initialize the database only after the host is in a known-good state, store a protected copy outside the machine, and review changes before accepting an updated baseline. Exclude volatile paths deliberately and monitor critical binaries, libraries, configuration, and service files. An integrity alert is evidence to investigate; legitimate package updates also change the baseline, and a database writable by an attacker on the same host can be replaced. The [AIDE system integrity guide](https://freedium-mirror.cfd/medium.com/@bektiaw/secure-linux-server-monitoring-system-integrity-with-aide-34ba289611b5) shows the initialization and check cycle.

## Authentication log review

Authentication events may be in `/var/log/secure` on RHEL-family systems, `/var/log/auth.log` on Debian-family systems, or only in the systemd journal. Check the distribution's logging configuration before assuming a path. A targeted first pass can count failed SSH logins and inspect recent privileged sessions:

```bash
sudo journalctl -u ssh --since today
sudo grep -h "Failed password" /var/log/secure /var/log/auth.log 2>/dev/null | tail -n 50
sudo last -F | head
```

Correlate source addresses and timestamps with inventory and expected automation; repeated failures can be benign scanners, stale credentials, or a compromised internal host. Forward security events to protected centralized storage, alert on meaningful patterns, and let the system's logrotate or journal retention policy manage files instead of applying ad-hoc ownership changes. Source context: [reviewing `/var/log/secure`](https://medium.com/@bornaly/why-i-monitor-var-log-secure-and-why-most-admins-dont-3a362b1ad415).
