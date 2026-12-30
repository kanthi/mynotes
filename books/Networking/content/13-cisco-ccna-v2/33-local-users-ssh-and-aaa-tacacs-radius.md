# Lesson 33 — Local Users, SSH and AAA with TACACS+ and RADIUS

## Why this matters on the exam

CCNA 200-301 v2.0 puts strong focus on secure device access: local `secret` credentials, SSHv2-only VTY lines, and comparing/configuring **AAA** with **TACACS+** vs. **RADIUS**—including local fallback so you never lock yourself out.

![Security controls, agentic AI guardrails, SNMP/Syslog, and Ansible IaC](../../images/diagram-ccna-security-ai-automation.svg)

## Local users first

Always hash passwords with `secret` (Type 8/9 scrypt/PBKDF2 on IOS XE, or Type 5 MD5 on legacy IOS)—never plaintext `password` (Type 7 is trivially reversible):
```cisco
HQ-R1(config)# username netadmin privilege 15 secret NetCo$Admin26
```

## SSH only

Telnet (TCP 23) sends usernames, passwords, and configs in cleartext. Enforce **SSHv2** (TCP 22):
```cisco
HQ-R1(config)# hostname HQ-R1
HQ-R1(config)# ip domain-name netco.local
HQ-R1(config)# crypto key generate rsa modulus 2048
HQ-R1(config)# ip ssh version 2
HQ-R1(config)# line vty 0 4
HQ-R1(config-line)# login local
HQ-R1(config-line)# transport input ssh
```

## Why a server?

Managing local accounts on 80 switches breaks down the moment an engineer leaves the company. **AAA (Authentication, Authorization, Accounting)** centralizes who can log in (**Authentication**), what commands they may run (**Authorization**), and a tamper-evident audit log of every command executed (**Accounting**).

## TACACS+ and RADIUS

| Feature | TACACS+ | RADIUS |
|---|---|---|
| Protocol & Port | **TCP 49** | **UDP 1812** (Auth/Authz), **1813** (Acct) *(legacy 1645/1646)* |
| Packet Encryption | Encrypts the **entire payload** (body) | Encrypts **only the password** field |
| AAA Separation | **Separates** Authentication, Authorization, and Accounting (supports per-command authorization!) | **Combines** Authentication and Authorization into one exchange |
| Origin | Cisco (open RFC 8907) | IETF open standard |
| Typical Enterprise Use | **Network device admin CLI** (routers/switches) | **Network access** (Wi-Fi 802.1X, VPN users, wired 802.1X) |

## Configuration with TACACS+

```cisco
HQ-R1(config)# aaa new-model
HQ-R1(config)# tacacs server ISE-PRIMARY
HQ-R1(config-server-tacacs)# address ipv4 10.10.30.20
HQ-R1(config-server-tacacs)# key NetCoTacacsKey!26
HQ-R1(config-server-tacacs)# exit
HQ-R1(config)# aaa group server tacacs+ TACACS-GRP
HQ-R1(config-sg-tacacs+)# server name ISE-PRIMARY
HQ-R1(config-sg-tacacs+)# exit
HQ-R1(config)# aaa authentication login default group TACACS-GRP local
HQ-R1(config)# aaa authorization exec default group TACACS-GRP local
HQ-R1(config)# aaa accounting exec default start-stop group TACACS-GRP
```

## The rule about the fallback

In `aaa authentication login default group TACACS-GRP local`, IOS falls back to **`local`** **ONLY when the TACACS+ server is unreachable** (timed out)—**NOT** when TACACS+ explicitly rejects a wrong password! Always keep one emergency local `privilege 15` account configured so you can recover if the TACACS+ server goes down.

## Troubleshoot

- `test aaa group tacacs+ netadmin <pass> legacy` — test TACACS+ connectivity without risking your current SSH session.
- `show ssh` / `show ip ssh` — verify SSHv2 active sessions and key size.
- `show aaa sessions` — inspect active AAA logins.

### Use case: the colleague who left on Friday

An engineer leaves NetCo on Friday afternoon. Because all 45 switches authenticate via **TACACS+** against Cisco ISE/Active Directory, disabling their single AD account immediately revokes CLI access across all 45 switches—and `accounting` logs confirm no unauthorized commands were run before departure.

## Summary

Harden device management with SSHv2, centralize CLI administration with TACACS+ (TCP 49, full-body encryption, per-command authorization), and always preserve a local fallback account.

## Key Takeaways

- **TACACS+**: TCP 49, encrypts **entire payload**, separates A-A-A → best for **device admin CLI**.
- **RADIUS**: UDP 1812/1813, encrypts **password only**, combines Auth+Authz → best for **802.1X / Wi-Fi / VPN users**.
- AAA `local` fallback triggers **only if the AAA server is unreachable**, never on a bad password rejection.

## Exercise

### Exercise 33 — Central logins with an emergency account

1. In Packet Tracer, connect `HQ-R1`, `PC1`, and a `Server` (enable **AAA → TACACS** on the Server with client `HQ-R1`, secret `NetCoKey`, and user `alice`).
2. Configure `HQ-R1` with SSHv2, an emergency local user `breakglass`, `aaa new-model`, TACACS+ pointing to the Server, and `aaa authentication login default group tacacs+ local`.
3. SSH from `PC1` as `alice` (succeeds via TACACS+), then disconnect the Server link and verify `breakglass` still logs in via `local` fallback!

## Quiz

### Quiz 33 — Local users, SSH and AAA

1. Which two characteristics distinguish **TACACS+** from **RADIUS**? (Choose two.)
   - A. TACACS+ uses TCP port 49
   - B. TACACS+ uses UDP port 1812
   - C. TACACS+ encrypts the entire packet body (not just the password)
   - D. TACACS+ combines Authentication and Authorization
2. When does `aaa authentication login default group TACACS-GRP local` consult the **local** database?
   - A. Whenever a user mistypes their TACACS+ password
   - B. Only when the TACACS+ server group is unreachable / times out
   - C. On every login simultaneously
   - D. Never, unless `no aaa new-model` is entered
3. Which protocol is the industry standard for **802.1X wireless and wired endpoint access**?
   - A. TACACS+
   - B. RADIUS
   - C. TFTP
   - D. CDP
4. Which line VTY command ensures Telnet is completely blocked and only SSH is accepted?
   - A. `transport input all`
   - B. `transport input ssh`
   - C. `login local`
   - D. `ip ssh version 2`

### Quiz 33 — Answer key and explanations

1. **A, C** — TACACS+ runs over TCP 49, encrypts the entire payload, and separates Authentication, Authorization, and Accounting.
2. **B** — Explicit `REJECT` from TACACS+ stops authentication immediately; `local` is consulted only if the server does not respond.
3. **B** — RADIUS (UDP 1812/1813) is used for 802.1X Wi-Fi/wired user authentication.
4. **B** — `transport input ssh` restricts VTY lines exclusively to SSH.
