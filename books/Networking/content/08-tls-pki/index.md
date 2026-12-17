---
title: Intro
---

# Intro

**TLS, PKI, and Cryptographic Protocols** — Understand modern transport and DNS cryptography: TLS 1.3 key schedules, 0-RTT replay defenses, session ticket fleets, Encrypted Client Hello (ECH), X.509 path building, CAA/ACME, Merkle Tree Certificates, DNSSEC failure modes and Root KSK rollover, DANE/TLSA, MTA-STS, and IPCrypt log privacy.

## How to use this part

Begin with [Inside the TLS 1.3 Key Schedule](10-tls13-key-schedule.md) and [TLS 1.3 0-RTT](12-tls13-0rtt-replay.md), then dive into PKI/X.509 (`20`–`20c`) and DNS/mail authentication (`11`, `15`–`15c`, `23`). Related tracks live in [Transport Internals](../08-transport-and-applications/index.md) and [HTTP, Proxies, and Traffic Delivery](../08-http-proxies/index.md).

## Chapters in this part

| Chapter | File |
|---------|------|
| [Inside the TLS 1.3 Key Schedule: HKDF, Three Secrets, and Every Key in a Handshake](10-tls13-key-schedule.md) | `10-tls13-key-schedule.md` |
| [The 2026 Root KSK Rollover: Trust Anchors, RFC 5011, and What Breaks When Keys Are Hard-Coded](11-root-ksk-rollover-rfc5011.md) | `11-root-ksk-rollover-rfc5011.md` |
| [TLS 1.3 0-RTT: Replaying Early Data, and What Actually Stops It](12-tls13-0rtt-replay.md) | `12-tls13-0rtt-replay.md` |
| [TLS Session Resumption in Practice: Tickets, Ticket Keys and Fleets](12b-tls-session-resumption-and-ticket-keys.md) | `12b-tls-session-resumption-and-ticket-keys.md` |
| [Encrypting IP Addresses in Logs with IPCrypt](13-ipcrypt-log-privacy.md) | `13-ipcrypt-log-privacy.md` |
| [Encrypted Client Hello: Hiding the Server Name](14-encrypted-client-hello.md) | `14-encrypted-client-hello.md` |
| [DNSSEC Failure Modes: SERVFAIL, Extended DNS Errors, Serve-Stale and NTAs](15-dnssec-failure-modes.md) | `15-dnssec-failure-modes.md` |
| [DANE and TLSA: Pinning TLS Keys in DNSSEC](15b-dane-tlsa-smtp.md) | `15b-dane-tlsa-smtp.md` |
| [MTA-STS and TLSRPT: Enforcing TLS for Mail Without DNSSEC](15c-mta-sts-and-tlsrpt.md) | `15c-mta-sts-and-tlsrpt.md` |
| [Merkle Tree Certificates: Keeping Post-Quantum TLS Handshakes Small](20-merkle-tree-certificates.md) | `20-merkle-tree-certificates.md` |
| [Who May Issue Your Certificate: CAA, ACME Challenges and Revocation After OCSP](20b-caa-acme-and-revocation.md) | `20b-caa-acme-and-revocation.md` |
| [X.509 Path Building Traps: Intermediates, nameConstraints and pathlen](20c-x509-path-building-name-constraints.md) | `20c-x509-path-building-name-constraints.md` |
| [Auditing DNS Against NIST SP 800-81r3](23-dns-nist-sp-800-81r3-audit.md) | `23-dns-nist-sp-800-81r3-audit.md` |
| [The P-256 CA Deadline: Distrust Dates, P-384 as an Interim, and Checking Your Chain](24-p256-ca-distrust-deadlines.md) | `24-p256-ca-distrust-deadlines.md` |
