# Lesson 35 — NAT and PAT on IOS XE Routers

## Why this matters on the exam

NAT/PAT is tested heavily in both multiple-choice exhibits (Inside Local vs. Inside Global terminology) and Packet Tracer CLI configuration labs (`ip nat inside`, `ip nat outside`, `overload`, and `show ip nat translations`).

## Why translate?

Internal NetCo hosts use RFC 1918 private addresses (`10.10.x.x`), which ISPs drop on the public Internet. **NAT (Network Address Translation)** rewrites private source IPs into routable public IPs at `HQ-R1`, and **PAT (Port Address Translation / NAT Overload)** maps thousands of private hosts onto **one single public IP** by tracking unique TCP/UDP source ports.

## The four terms

Think of **Inside/Outside** as *who owns the device*, and **Local/Global** as *whose perspective (LAN vs. Internet)*:

| Term | Meaning | NetCo Example (`PC1` → `8.8.8.8`) |
|---|---|---|
| **Inside Local** | Private IP of internal host (seen inside LAN) | `10.10.10.10` |
| **Inside Global** | Public IP representing internal host (seen on Internet) | `203.0.113.2` |
| **Outside Local** | IP of external server as seen from inside LAN | `8.8.8.8` |
| **Outside Global** | Real public IP of external server on Internet | `8.8.8.8` |

## Step 1 for all kinds: mark the interfaces

Every NAT type on IOS XE requires tagging LAN interfaces as `inside` and WAN/ISP interfaces as `outside`:
```cisco
HQ-R1(config)# interface g0/0
HQ-R1(config-if)# ip nat inside
HQ-R1(config)# interface g0/1
HQ-R1(config-if)# ip nat outside
```

## Static NAT

Permanent 1-to-1 mapping—used when an internal web server (`10.10.30.50`) must be reachable from the Internet at a fixed public IP (`203.0.113.10`):
```cisco
HQ-R1(config)# ip nat inside source static 10.10.30.50 203.0.113.10
```

## Dynamic NAT with a pool

Maps internal hosts matching an ACL to a pool of public IPs (1-to-1, first-come first-served; fails once the pool is full):
```cisco
HQ-R1(config)# access-list 1 permit 10.10.0.0 0.0.255.255
HQ-R1(config)# ip nat pool PUB-POOL 203.0.113.10 203.0.113.14 netmask 255.255.255.248
HQ-R1(config)# ip nat inside source list 1 pool PUB-POOL
```

## PAT

Appends **`overload`** to either a pool or the outside interface itself—letting thousands of hosts share `G0/1`'s single public IP:
```cisco
HQ-R1(config)# access-list 1 permit 10.10.0.0 0.0.255.255
HQ-R1(config)# ip nat inside source list 1 interface g0/1 overload
```

## Read the table

```text
HQ-R1# show ip nat translations
Pro Inside global      Inside local       Outside local      Outside global
tcp 203.0.113.2:1025   10.10.10.10:51422  8.8.8.8:443        8.8.8.8:443
icmp 203.0.113.2:1     10.10.10.10:1      8.8.8.8:1          8.8.8.8:1
```
Notice `:1025` appended to `203.0.113.2`—the classic signature of **PAT (`overload`)**!

## Troubleshoot with one command

Run **`show ip nat statistics`** to inspect `Total active translations`, `Outside interfaces`, `Inside interfaces`, `Hits`, and `Misses`.
- **Fault 1: the branch has no Internet:** Either `ip nat inside`/`outside` was reversed/missing, the NAT ACL (`access-list 1`) forgot the new branch subnet `10.20.10.0 0.0.0.255`, or `ip route 0.0.0.0 0.0.0.0` is missing.
- **Fault 2: only two people in the laboratory have Internet:** Engineer configured a 2-IP Dynamic NAT pool **without the `overload` keyword**! Once 2 hosts grab both public IPs, the 3rd user is dropped until a translation times out. Adding `overload` fixes it immediately.

### Use case: "The website works, I can see it here"

A NetCo developer tests a new public portal (`10.10.30.50`) from their desk and says it's live, yet external customers get timeouts. `show ip nat translations` shows PAT entries for outbound traffic, but no static NAT entry for `10.10.30.50`. Adding `ip nat inside source static 10.10.30.50 203.0.113.10` (and permitting TCP 443 inbound) brings the site online externally.

## Summary

NAT translates private RFC 1918 addresses to public IPs using `ip nat inside`/`outside`, with Static NAT for inbound servers and PAT (`overload`) for scalable outbound Internet access.

## Key Takeaways

- **Inside Local** = private LAN IP; **Inside Global** = public translated IP.
- Always check four things when NAT fails: `ip nat inside`/`outside`, matching ACL, `overload` keyword, and default route.
- Dynamic NAT without `overload` caps concurrent users to the exact number of public IPs in the pool.

## Exercise

### Exercise 35 — Bring a company to the Internet

1. In Packet Tracer, connect `PC1 (10.10.10.10)`, `PC2 (10.10.10.20)`, and `WebSrv (10.10.30.50)` behind `HQ-R1` (`G0/1` `203.0.113.2/30`), linked to `ISP` (`203.0.113.1/30`, loopback `8.8.8.8/32`).
2. Configure PAT (`overload`) on `G0/1` for `10.10.0.0/16` and Static NAT for `WebSrv` (`10.10.30.50` → `203.0.113.10`).
3. Ping `8.8.8.8` from both PCs and verify unique translated ports in `show ip nat translations` and `show ip nat statistics`.

## Quiz

### Quiz 35 — NAT and PAT

1. In Cisco NAT terminology, what is the **Inside Global** address?
   - A. The private RFC 1918 address assigned to an internal PC
   - B. The public IP address that represents an internal host on the Internet
   - C. The public IP address of an external web server
   - D. The router's loopback IP
2. Only 4 users in a 50-user office can browse the Internet simultaneously via a 4-IP NAT pool. Which keyword is missing from `ip nat inside source list 1 pool PUB`?
   - A. `static`
   - B. `overload`
   - C. `extendable`
   - D. `reversible`
3. Which command displays active NAT translation mappings including translated TCP/UDP port numbers?
   - A. `show ip nat translations`
   - B. `show ip arp`
   - C. `show access-lists`
   - D. `show ip route nat`
4. Which two interface commands are mandatory for NAT to operate on an IOS XE router?
   - A. `ip nat inside` and `ip nat outside`
   - B. `ip nat enable` and `ip nat disable`
   - C. `switchport mode trunk` and `no shutdown`
   - D. `ip helper-address` and `ip nat pool`

### Quiz 35 — Answer key and explanations

1. **B** — Inside Local = private IP; Inside Global = translated public IP facing the outside network.
2. **B** — Without `overload` (PAT), Dynamic NAT maps 1-to-1 and exhausts a 4-IP pool at 4 users.
3. **A** — `show ip nat translations` lists Inside Global, Inside Local, Outside Local, and Outside Global entries.
4. **A** — IOS XE only translates packets traversing between an `ip nat inside` interface and an `ip nat outside` interface.
