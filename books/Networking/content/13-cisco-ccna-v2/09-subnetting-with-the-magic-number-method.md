# Lesson 09 — Subnetting with the Magic Number Method

## Why this matters on the exam

You should be able to find the network ID, first/last usable host, and broadcast address for any IPv4 prefix in under 20 seconds—without writing out 32 bits of binary.

![IPv4 Magic Number subnetting, VLSM allocation, and IPv6 prefix hierarchy](../../images/diagram-ccna-subnet-vlsm-ipv6.svg)

## Why divide a network?

Subnetting shrinks broadcast domains, enforces security boundaries between departments (Users vs. Voice vs. IoT), and avoids wasting IPv4 space on small point-to-point links.

## The magic number method

1. Identify the **interesting octet** (the octet where the subnet mask is neither `255` nor `0`).
2. Calculate the **Magic Number (block size):** $\text{Block} = 256 - \text{Mask Octet}$.
3. Count up from `0` in multiples of the block size to find the multiple $\le$ the IP's octet value → **Network ID**.
4. Next multiple minus `1` → **Broadcast address**.
5. Everything strictly between Network ID and Broadcast → **Usable host range**.

| Prefix | Mask Octet | Block Size | Usable Hosts (in 4th octet) |
|---|---|---|---|
| `/25` | `.128` | `128` | `126` |
| `/26` | `.192` | `64` | `62` |
| `/27` | `.224` | `32` | `30` |
| `/28` | `.240` | `16` | `14` |
| `/29` | `.248` | `8` | `6` |
| `/30` | `.252` | `4` | `2` |

### Worked example 1: `10.10.10.77/27`

- `/27` = `255.255.255.224` → interesting octet is the **4th** (`224`).
- Magic number: `256 - 224 = 32`.
- Multiples of 32: `0, 32, 64, 96`. Since `64 <= 77 < 96`:
  - **Network ID:** `10.10.10.64/27`
  - **First usable:** `10.10.10.65`
  - **Last usable:** `10.10.10.94`
  - **Broadcast:** `10.10.10.95`

### Worked example 2: the interesting octet is the third

Find the subnet for `10.20.47.15/22`:
- `/22` = `255.255.252.0` → interesting octet is the **3rd** (`252`).
- Magic number: `256 - 252 = 4`.
- Multiples of 4 near 47: `44, 48`.
  - **Network ID:** `10.20.44.0/22`
  - **First usable:** `10.20.44.1`
  - **Last usable:** `10.20.47.254`
  - **Broadcast:** `10.20.47.255`

### Worked example 3: `172.16.200.130/20`

- `/20` = `255.255.240.0` → interesting octet is the **3rd** (`240`).
- Magic number: `256 - 240 = 16`.
- Multiples of 16 near 200: `192` (`16 * 12`), `208`.
  - **Network ID:** `172.16.192.0/20`
  - **Broadcast:** `172.16.207.255`
  - **Usable hosts:** `172.16.192.1` – `172.16.207.254` ($2^{12} - 2 = 4{,}094$ hosts).

## How many subnets, how many hosts

- **Number of subnets:** $2^s$, where $s$ is the number of borrowed host bits.
- **Usable hosts per subnet:** $2^h - 2$, where $h = 32 - \text{prefix}$ (subtract 2 for network ID and broadcast).

## Choose the right size

Need 50 hosts? Check powers of 2: $2^5 - 2 = 30$ (too small), $2^6 - 2 = 62$ (fits!). Borrow `32 - 6 = /26`.

## Two special prefixes

- **`/30` (`255.255.255.252`):** 2 usable hosts—traditional point-to-point router transit link.
- **`/31` (RFC 3021):** 2 usable addresses with no network/broadcast overhead—modern point-to-point router links.
- **`/32` (`255.255.255.255`):** Single host route or router **Loopback** address.

## Are two hosts in the same network?

To test if `10.10.10.62/26` and `10.10.10.65/26` are in the same subnet: block size is `64` (`0–63` vs. `64–127`). `.62` is in `10.10.10.0/26` and `.65` is in `10.10.10.64/26`—**different subnets**, so traffic must cross a router.

### Use case: a school with one network for everybody

A school puts 400 students, 40 teachers, 20 admin PCs, and 15 IP cameras into one flat `192.168.0.0/22`. Broadcast storms from student laptops slow admin apps, and any student can reach the camera management web UI. Splitting into four VLANs/subnets (`10.50.0.0/23` Students, `10.50.2.0/26` Teachers, `10.50.2.64/27` Admin, `10.50.2.96/27` Cameras) isolates broadcasts and enables clean ACLs.

## Summary

The magic number (`256 - mask octet`) turns any IPv4 prefix into instant block boundaries without binary conversion.

## Key Takeaways

- Always find the interesting octet first, then compute `256 - mask octet`.
- Usable hosts = $2^h - 2$ (except `/31` point-to-point and `/32` host routes).
- Two hosts only communicate directly at Layer 2 if their network IDs match.

## Exercise

### Exercise 09 — Divide a network into four parts

1. Divide `192.168.50.0/24` into **4 equal subnets** (`/26`, block size 64). List the Network ID, first host, last host, and broadcast for all four subnets.
2. In Packet Tracer, assign a router `G0/0` = `192.168.50.1/26` and `G0/1` = `192.168.50.65/26`. Place `PC1` (`192.168.50.10/26`) on `G0/0` and `PC2` (`192.168.50.70/26`) on `G0/1`.
3. Verify end-to-end ping across the router and confirm routes with `show ip route connected`.

## Quiz

### Quiz 09 — Subnetting

1. What is the broadcast address for `10.10.10.77/27`?
   - A. `10.10.10.64`
   - B. `10.10.10.94`
   - C. `10.10.10.95`
   - D. `10.10.10.127`
2. Which subnet mask accommodates at least 50 usable hosts while wasting the fewest addresses?
   - A. `/25`
   - B. `/26`
   - C. `/27`
   - D. `/28`
3. Are `172.16.19.250/22` and `172.16.20.10/22` in the same subnet?
   - A. Yes — both are in `172.16.16.0/22`
   - B. No — `.19.250` is in `172.16.16.0/22` and `.20.10` is in `172.16.20.0/22`
   - C. Yes — both are in `172.16.0.0/16`
   - D. No — `.19.250` is a broadcast address
4. How many usable host addresses are in a `/29` subnet?
   - A. 4
   - B. 6
   - C. 8
   - D. 14

### Quiz 09 — Answer key and explanations

1. **C** — `/27` block size is 32 (`64–95`); broadcast is `.95`.
2. **B** — `/26` provides $2^6 - 2 = 62$ usable hosts; `/27` only provides 30.
3. **B** — `/22` block size in the 3rd octet is 4 (`16–19` vs. `20–23`).
4. **B** — `/29` leaves 3 host bits: $2^3 - 2 = 6$ usable hosts.
