# Lesson 36 — DNS Records and Name Resolution

## Why this matters on the exam

DNS sits behind almost every "the network is down" ticket. CCNA tests recursive vs. authoritative resolution, core record types (`A`, `AAAA`, `CNAME`, `MX`, `PTR`, `NS`, `TXT`), and diagnosing DNS failures with `nslookup` and `dig`.

## From the name to the address

When a browser looks up `portal.netco.lab` (UDP 53; TCP 53 for large replies and zone transfers):
1. Checks the OS **local cache** and `/etc/hosts`.
2. Sends a **recursive query** to the configured **DNS Resolver** (e.g., `10.10.30.10` or `8.8.8.8`).
3. If uncached, the resolver queries **Root (`.`)** → **TLD** → **Authoritative nameserver**, caches the answer for its **TTL**, and returns the IP to the client.

## The record types

| Record | Purpose | Example |
|---|---|---|
| **`A`** | Maps hostname → **IPv4** address | `portal.netco.lab → 203.0.113.10` |
| **`AAAA`** | Maps hostname → **IPv6** address | `portal.netco.lab → 2001:db8:cafe::10` |
| **`CNAME`** | Alias pointing one hostname → another canonical hostname | `www.netco.lab → portal.netco.lab` |
| **`MX`** | Mail exchanger for a domain (lowest priority number wins!) | `10 mail1.netco.lab`, `20 mail2.netco.lab` |
| **`PTR`** | Reverse lookup: IP address → hostname | `10.113.0.203.in-addr.arpa → portal.netco.lab` |
| **`NS`** | Delegates authoritative nameservers for a zone | `netco.lab → ns1.netco.lab` |
| **`TXT`** | Arbitrary text (SPF, DKIM, DMARC email authentication, domain ownership) | `"v=spf1 mx -all"` |

## Two answers for one name

- **Split-horizon (Split-Brain) DNS:** Internal NetCo DNS resolves `portal.netco.lab` to private `10.10.30.50`, while public external DNS resolves it to `203.0.113.10`—avoiding hairpin NAT.
- **Round-robin / Dual-stack:** A hostname can return multiple `A` records (basic load distribution) and both `A` + `AAAA` records (clients prefer IPv6 via Happy Eyeballs).

## The tools

- **`nslookup portal.netco.lab`** (Windows/macOS/Linux): Quick `A`/`AAAA` check (`nslookup -type=mx netco.lab` for mail records).
- **`dig portal.netco.lab`** (macOS/Linux): Shows exact query time, **status (`NOERROR` vs. `NXDOMAIN` vs. `SERVFAIL`)**, **TTL**, and answering server.

## Symptom and record

### Fault 1: the slow website
A dual-stack site publishes a broken `AAAA` record pointing to an old IPv6 server alongside a working `A` record. Clients try IPv6 first, wait for timeout, and fall back to IPv4—adding a 5-second delay to every page load.

### Fault 2: our mail is refused
Missing **`PTR`** (reverse DNS) or missing **`TXT` (SPF/DKIM)** records cause receiving mail servers to reject NetCo's outbound email as spam, even though the `A` and `MX` records are correct.

### Use case: a new website, and no more mail

NetCo's marketing agency moves the public DNS zone to a new hosting provider and updates the `NS` records without copying the old zone's **`MX`** and **`TXT` (SPF)** records. The shiny new website loads fine (`A` record exists), yet every incoming email bounces! Running `dig mx` returns an empty ANSWER section—restoring the `MX` and `TXT` records resumes mail flow immediately.

## Summary

DNS translates names to IPv4/IPv6 addresses, mail servers, and aliases; reading `nslookup`/`dig` answers by record type resolves most application-layer reachability tickets quickly.

## Key Takeaways

- `A` = IPv4, `AAAA` = IPv6, `CNAME` = alias, `MX` = mail (lower priority preferred), `PTR` = reverse IP→name, `TXT` = SPF/DKIM/DMARC.
- `NXDOMAIN` means the domain name does not exist; `SERVFAIL` means the authoritative server failed or DNSSEC broke.
- Always test IP reachability (`ping <IP>`) before blaming DNS—and test `nslookup` whenever IP works but hostnames fail.

## Exercise

### Exercise 36 — Three problems with names

1. In Packet Tracer, configure `DNS-Server (10.10.30.10)` with an **A record** (`portal.netco.lab → 10.10.30.50`) and a **CNAME** (`www.netco.lab → portal.netco.lab`).
2. Point `PC1` to `10.10.30.10` and verify `nslookup portal.netco.lab` and `nslookup www.netco.lab`.
3. Break `PC1`'s DNS server IP to `10.10.30.99`, observe `ping 10.10.30.50` still succeeds while opening `portal.netco.lab` in the Web Browser fails, then restore DNS.

## Quiz

### Quiz 36 — DNS records and name resolution

1. Which DNS record type maps a hostname to an **IPv6** address?
   - A. `A`
   - B. `AAAA`
   - C. `CNAME`
   - D. `PTR`
2. A domain has two `MX` records: `10 mail1.netco.lab` and `20 mail2.netco.lab`. Which server receives incoming mail first?
   - A. `mail2.netco.lab` (higher priority value)
   - B. `mail1.netco.lab` (lower priority number = higher preference)
   - C. Both equally
   - D. Neither until a `CNAME` is added
3. Which DNS record type performs a **reverse lookup** (IP address to hostname)?
   - A. `NS`
   - B. `TXT`
   - C. `PTR`
   - D. `A`
4. Which DNS response code indicates that the queried hostname does not exist in the authoritative zone?
   - A. `NOERROR`
   - B. `NXDOMAIN`
   - C. `REFUSED`
   - D. `TIMEOUT`

### Quiz 36 — Answer key and explanations

1. **B** — `A` = 32-bit IPv4; `AAAA` = 128-bit IPv6.
2. **B** — Lower `MX` preference values are tried first (`10` before `20`).
3. **C** — `PTR` (Pointer) records map IPs back to hostnames in reverse DNS zones.
4. **B** — `NXDOMAIN` = Non-Existent Domain.
