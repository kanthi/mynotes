# Lesson 08 — IPv4 Addresses: Structure, Public, Private and Special Ranges

## Why this matters on the exam

Every routing, ACL, NAT, and subnetting question builds on fast binary-to-decimal fluency and instant recognition of RFC 1918 private and special-purpose IPv4 ranges.

## Thirty-two bits in four groups

An IPv4 address is **32 bits** split into four 8-bit **octets** (`0–255`). Each bit position in an octet has a fixed power-of-two weight:

| Bit | 128 | 64 | 32 | 16 | 8 | 4 | 2 | 1 |
|---|---|---|---|---|---|---|---|---|
| Power | $2^7$ | $2^6$ | $2^5$ | $2^4$ | $2^3$ | $2^2$ | $2^1$ | $2^0$ |

### Worked example: decimal to binary

Convert `192` and `168` to 8-bit binary by subtracting the largest fitting weights from left to right:
- `192`: `128` fits (rem 64), `64` fits (rem 0) → **`11000000`**.
- `168`: `128` fits (rem 40), `64` no, `32` fits (rem 8), `16` no, `8` fits (rem 0) → **`10101000`**.

### Worked example: binary to decimal

Convert `11011010` to decimal by summing every position with a `1`:
`128 + 64 + 0 + 16 + 8 + 0 + 2 + 0 = 218`.

## Network part and host part

A **subnet mask** (e.g., `255.255.255.0` or `/24`) marks which leading bits identify the **network** (`1` bits) and which trailing bits identify the **host** (`0` bits). All hosts on the same LAN share identical network bits.

## Where the classes went

Legacy classful boundaries (`Class A 1–126 /8`, `Class B 128–191 /16`, `Class C 192–223 /24`, `Class D 224–239 Multicast`, `Class E 240–255 Experimental`) were replaced by **CIDR (Classless Inter-Domain Routing)** in 1993 so networks can use any prefix length (`/1` to `/32`). Still recognize the old class ranges—exam questions reference them for default masks and multicast.

## Public and private addresses

**RFC 1918 private addresses** are free for internal LANs and are not routable on the public Internet (they require NAT/PAT at the edge):

| Private Range | CIDR Prefix | Typical Scale |
|---|---|---|
| `10.0.0.0` – `10.255.255.255` | `10.0.0.0/8` | Large enterprise (NetCo uses `10.x.x.x`) |
| `172.16.0.0` – `172.31.255.255` | `172.16.0.0/12` | Medium enterprise / transit links |
| `192.168.0.0` – `192.168.255.255` | `192.168.0.0/16` | Small office / home networks |

All other unicast ranges (excluding special reservations below) are **public** globally routable IPv4 addresses.

## Special ranges you must recognize

| Range | Purpose |
|---|---|
| `127.0.0.0/8` | **Loopback** (`127.0.0.1` tests the local TCP/IP stack; never leaves the NIC) |
| `169.254.0.0/16` | **APIPA / Link-local** (auto-assigned when DHCP fails) |
| `100.64.0.0/10` | **Carrier-Grade NAT (CGNAT / RFC 6598)** shared ISP space |
| `224.0.0.0/4` | **Multicast** (e.g., `224.0.0.5` All OSPF Routers, `224.0.0.6` OSPF DR/BDR) |
| `255.255.255.255/32` | **Limited broadcast** (all hosts on local link; never forwarded by routers) |
| `0.0.0.0/0` | **Default route** (matches any destination) |

## Three kinds of destination

- **Unicast:** One-to-one delivery to a single host.
- **Broadcast:** One-to-all delivery within a single Layer 2 broadcast domain.
- **Multicast:** One-to-many delivery only to hosts subscribed to that multicast group (`224.0.0.0–239.255.255.255`).

### Use case: two companies, one address

NetCo acquires a smaller vendor that also built its entire HQ on `192.168.1.0/24` and `10.10.10.0/24`. Connecting their sites directly over an IPsec VPN fails because both companies overlap on `10.10.10.0/24`. Short-term fix: **NAT** across the VPN boundary; long-term fix: renumber the acquired site into NetCo's clean `10.40.0.0/16` block.

## Summary

IPv4 addresses combine 32-bit binary math with CIDR prefix lengths and well-defined private, loopback, APIPA, and multicast ranges.

## Key Takeaways

- Memorize RFC 1918: `10.0.0.0/8`, `172.16.0.0/12` (`172.16–172.31`), and `192.168.0.0/16`.
- Seeing `169.254.x.x` on a PC immediately tells you **DHCP failed**.
- `172.32.0.1` is a **public** IP (outside `172.16–172.31`); exams love that trap.

## Exercise

### Exercise 08 — Check an address list before it is used

1. Classify each address as **Private**, **Public**, **APIPA**, **Loopback**, or **Multicast**: `172.31.255.10`, `172.32.0.10`, `169.254.44.12`, `127.0.5.1`, `224.0.0.5`, `10.254.0.1`.
2. In Packet Tracer, connect a PC to a switch with **no DHCP server**, set the PC's IP Configuration to **DHCP**, wait ~10 seconds, and verify with `ipconfig` that it self-assigns a `169.254.x.x/16` APIPA address.

## Quiz

### Quiz 08 — IPv4 addresses

1. Which IPv4 address is a **public** routable address?
   - A. `10.255.0.1`
   - B. `172.16.254.1`
   - C. `172.32.1.1`
   - D. `192.168.99.1`
2. A workstation configured for DHCP displays IP address `169.254.18.92`. What does this indicate?
   - A. Static IP conflict
   - B. The workstation could not reach a DHCP server and fell back to APIPA
   - C. The workstation is on a multicast group
   - D. NAT overload is misconfigured
3. What is the binary value of decimal `192`?
   - A. `11000000`
   - B. `10100000`
   - C. `11100000`
   - D. `10010000`
4. Which range is reserved for IPv4 multicast?
   - A. `127.0.0.0/8`
   - B. `169.254.0.0/16`
   - C. `224.0.0.0/4`
   - D. `100.64.0.0/10`

### Quiz 08 — Answer key and explanations

1. **C** — RFC 1918 `/12` spans `172.16.0.0` to `172.31.255.255`; `172.32.1.1` is public.
2. **B** — `169.254.0.0/16` is APIPA (Automatic Private IP Addressing), assigned when DHCP times out.
3. **A** — `128 + 64 = 192` → `11000000`.
4. **C** — `224.0.0.0` through `239.255.255.255` (`224.0.0.0/4`) is IPv4 multicast.
