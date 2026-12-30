# Lesson 38 — ACL Logic, Wildcard Masks and Standard ACLs

## Why this matters on the exam

Access Control Lists (ACLs) filter traffic, restrict SSH management (`access-class`), and identify NAT subnets. Wildcard math, top-down first-match evaluation, and the invisible **implicit `deny any`** are high-frequency CCNA exam topics.

## The logic in three sentences

1. IOS evaluates ACL entries (ACEs) strictly **top-down** and stops at the **very first match** (`permit` or `deny`).
2. Every ACL ends with an invisible **implicit `deny any`**—if you write an ACL with only `deny` lines and no `permit`, it blocks **100% of traffic**!
3. You may apply at most **one ACL per interface, per protocol (IPv4/IPv6), per direction (`in` or `out`)**.

## The wildcard mask

A **wildcard mask** is the bitwise inverse of a subnet mask (`255.255.255.255 - Subnet Mask`):
- **`0` bit** = **must match** exactly.
- **`1` bit** = **don't care** (ignore this bit).

| Prefix | Subnet Mask | Wildcard Mask | Shortcut |
|---|---|---|---|
| `/32` (single host) | `255.255.255.255` | `0.0.0.0` | `host <ip>` |
| `/24` | `255.255.255.0` | `0.0.0.255` | — |
| `/26` | `255.255.255.192` | `0.0.0.63` | — |
| `/16` | `255.255.0.0` | `0.0.255.255` | — |
| `/0` (all IPs) | `0.0.0.0` | `255.255.255.255` | `any` |

### Worked example
Match `10.10.10.64/27`:
- Subnet mask = `255.255.255.224`.
- Wildcard = `255.255.255.255 - 255.255.255.224 = 0.0.0.31`.
- ACL line: `permit 10.10.10.64 0.0.0.31`.

### The other direction: from a range to a line
Match `10.20.16.0` through `10.20.19.255` (4 contiguous `/24`s = `/22`, mask `255.255.252.0`):
- Wildcard = `0.0.3.255` → `permit 10.20.16.0 0.0.3.255`.

## Standard and extended

- **Standard ACL (`1–99`, `1300–1999`, or `ip access-list standard`):** Matches **Source IP ONLY**. Place **closest to the destination** so you don't accidentally block the source from reaching other valid subnets!
- **Extended ACL (`100–199`, `2000–2699`, or `ip access-list extended`):** Matches Source IP, Destination IP, Protocol, and TCP/UDP Ports. Place **closest to the source**.

## Numbered and named

Prefer **named ACLs** (`ip access-list standard MGMT-SSH`) because they are self-documenting and let you insert or delete individual lines by **sequence number** (`10`, `20`, `30`) without deleting the whole list.

## Apply the ACL

- On a routed interface: `ip access-group <name|num> {in | out}`
- On VTY management lines: **`access-class <name|num> in`** (NOT `ip access-group`!)

## Protect the management access

Restrict SSH on `HQ-R1` so only NetCo's Management VLAN (`10.10.99.0/24`) and admin jump host (`10.10.30.15`) can connect:
```cisco
HQ-R1(config)# ip access-list standard MGMT-SSH
HQ-R1(config-std-nacl)# permit host 10.10.30.15
HQ-R1(config-std-nacl)# permit 10.10.99.0 0.0.0.255
HQ-R1(config-std-nacl)# deny any log
HQ-R1(config-std-nacl)# exit
HQ-R1(config)# line vty 0 4
HQ-R1(config-line)# access-class MGMT-SSH in
```

### Use case: locked out, 120 kilometers away

An engineer SSHs into `BR1-R1` from `10.10.99.10` and applies `access-class 10 in` to `line vty 0 4`—after typing `access-list 10 permit 10.20.99.0 0.0.0.255` (forgetting HQ's `10.10.99.0/24`!). The moment they log out, nobody at HQ can SSH back in. Always test from a second terminal before closing your first session, and keep `reload in 10` active during remote ACL edits.

## Summary

ACLs match top-down with an implicit `deny any`; use wildcard masks (`255 - mask`), place standard ACLs near destinations, and protect SSH with `access-class <acl> in` on VTY lines.

## Key Takeaways

- Wildcard `0` = match, `1` = ignore (`255.255.255.255 - subnet mask`).
- Always include at least one `permit` statement or the implicit `deny any` drops everything.
- Apply ACLs to interfaces with **`ip access-group`**, and to VTY lines with **`access-class`**.

## Exercise

### Exercise 38 — Protect the management access

1. In Packet Tracer, configure `HQ-R1` with SSHv2 and two PCs: `AdminPC (10.10.99.10)` and `UserPC (10.10.10.10)`.
2. Create named standard ACL `MGMT-SSH` permitting only `10.10.99.0 0.0.0.255` and apply `access-class MGMT-SSH in` under `line vty 0 4`.
3. Verify `AdminPC` can SSH to `HQ-R1`, `UserPC` is refused, and match counters increment in `show access-lists`.

## Quiz

### Quiz 38 — ACL logic and standard ACLs

1. What is the wildcard mask for a `/26` (`255.255.255.192`) subnet?
   - A. `0.0.0.192`
   - B. `0.0.0.63`
   - C. `0.0.0.64`
   - D. `0.0.0.31`
2. Where should a **Standard IPv4 ACL** normally be placed in a network?
   - A. As close to the source as possible
   - B. As close to the destination as possible
   - C. Only on Layer 2 switches
   - D. Only on ISP routers
3. Which command applies standard ACL `MGMT-SSH` to restrict inbound SSH connections on `line vty 0 4`?
   - A. `ip access-group MGMT-SSH in`
   - B. `access-class MGMT-SSH in`
   - C. `ip nat inside source list MGMT-SSH`
   - D. `transport input MGMT-SSH`
4. An engineer creates an ACL containing only `deny host 10.10.10.50` and applies it inbound on `G0/0`. What happens to traffic from `10.10.10.10`?
   - A. Permitted
   - B. Dropped by the implicit `deny any` at the end of the ACL
   - C. Routed to the default gateway
   - D. Translated by NAT

### Quiz 38 — Answer key and explanations

1. **B** — `255 - 192 = 63` → `0.0.0.63`.
2. **B** — Because standard ACLs only filter Source IP, placing them near the destination prevents accidentally blocking that source from other destinations.
3. **B** — VTY lines always use `access-class <name|num> in`; routed interfaces use `ip access-group`.
4. **B** — Every ACL ends with an implicit `deny any`, so an ACL with no `permit` line blocks all traffic.
