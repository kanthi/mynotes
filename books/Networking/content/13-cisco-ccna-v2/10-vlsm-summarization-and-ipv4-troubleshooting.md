# Lesson 10 — VLSM, Summarization and IPv4 Troubleshooting

## Why this matters on the exam

VLSM allocation, route summarization, and diagnosing subtle mask/gateway/overlap faults appear in both multiple-choice exhibits and Packet Tracer/IOS simulation labs.

## VLSM: every network its own size

**Variable Length Subnet Masking (VLSM)** assigns different prefix lengths from one parent block so large LANs get `/25` or `/26` while WAN links get `/30`. **Golden rule:** Always allocate the **largest subnet first** to guarantee clean power-of-two alignment with zero overlaps.

### Worked example: the plan for Branch-2

Allocate from `10.30.0.0/24` for NetCo Branch-2:
- **Users (100 hosts)** → needs `/25` (126 hosts, block 128) → `10.30.0.0/25` (`.0` – `.127`)
- **Voice (40 hosts)** → needs `/26` (62 hosts, block 64) → `10.30.0.128/26` (`.128` – `.191`)
- **Printers/IoT (12 hosts)** → needs `/28` (14 hosts, block 16) → `10.30.0.192/28` (`.192` – `.207`)
- **WAN link to HQ (2 hosts)** → needs `/30` (2 hosts, block 4) → `10.30.0.208/30` (`.208` – `.211`)

## Summary routes

**Route summarization (supernetting)** collapses multiple contiguous prefixes into a single shorter prefix in the routing table—shrinking RIB size and insulating core routers from edge link flaps.

### How to calculate a summary

Summarize `10.20.16.0/24`, `10.20.17.0/24`, `10.20.18.0/24`, and `10.20.19.0/24`:
1. Write the changing octet (3rd) in binary:
   - `16` = `000100 00`
   - `17` = `000100 01`
   - `18` = `000100 10`
   - `19` = `000100 11`
2. Count matching leading bits from the left: `8 + 8 + 6 = 22` bits → **`10.20.16.0/22`**.

### Know what a summary does not cover

A summary must start on a valid multiple of its block size. If you summarize `10.20.16.0/24` through `10.20.18.0/24` as `10.20.16.0/22`, it **also** covers `10.20.19.0/24`—ensure `.19.0/24` does not live behind another router, or you will blackhole or misroute traffic.

## How a host decides

Before transmitting, a host compares its own `(IP AND Mask)` against `(Destination IP AND Mask)`:
- **Same network:** ARP directly for the **Destination IP** and send the frame to its MAC.
- **Different network:** ARP for the **Default Gateway IP** and send the frame to the gateway's MAC.

## Four classic faults

### Fault 1: the mask is too short
Host has `10.10.10.10/16` instead of `/24`. When pinging `10.10.20.10`, it thinks `.20.10` is on the local LAN and sends an ARP Request instead of using its default gateway—which fails unless Proxy ARP hides the bug.

### Fault 2: the mask is too long
Host has `10.10.10.10/28` (`.0–.15`) while its gateway is `10.10.10.1` and a local printer is `10.10.10.50`. Reaching `.50` routes unnecessarily through the gateway (or fails if the gateway is outside `.0–.15`).

### Fault 3: the gateway is wrong
Host can ping local neighbors on the same VLAN, but **all** off-subnet pings fail. Check `ipconfig` / `show ip route`.

### Fault 4: two devices, one address, or two networks that overlap
Duplicate IP causes intermittent drops and flapping ARP entries. Overlapping subnets on two router interfaces are rejected by IOS with `% 10.30.0.0 overlaps with GigabitEthernet0/0`.

### All four in one table

| Fault | Local LAN Ping | Remote Subnet Ping | Primary Clue |
|---|---|---|---|
| Mask too short | Works | Fails (sends ARP for remote IP) | Host thinks remote subnet is local |
| Mask too long | Partial (only inside small block) | Fails if gateway is outside block | Gateway unreachable / asymmetric path |
| Wrong gateway | Works | Fails completely | `ipconfig` gateway typo or wrong subnet |
| Duplicate / Overlap | Intermittent / fails | Intermittent / IOS rejects config | Flapping MAC in `show ip arp` |

### Use case: the shop with 200 users and 12 cash desks

A retail store has 200 guest Wi-Fi devices and 12 POS cash desks in `192.168.10.0/24`. Cash desks are statically configured `.1–.15` while DHCP starts at `.10`. Every busy afternoon, guests receive `.10–.15` and knock cash desks offline. Fix: carve a separate VLSM subnet (`10.60.1.0/24` Guests, `10.60.2.0/28` POS) with dedicated VLANs and excluded gateway addresses.

## Summary

Allocate VLSM largest-first, verify summary alignment in binary, and diagnose IPv4 host reachability by checking how the host's mask and gateway steer ARP.

## Key Takeaways

- VLSM order: **largest host requirement first**, smallest (`/30`) last.
- Summary prefix length = total matching leftmost bits across all included subnets.
- Local works + remote fails = check **default gateway** and **subnet mask**.

## Exercise

### Exercise 10 — Plan the addresses of a small branch

1. Take `10.30.10.0/24` and design a VLSM plan for: Office (50 hosts), VoIP (20 hosts), Management (10 hosts), and 2 WAN links (2 hosts each).
2. Build the Office + VoIP + WAN topology in Packet Tracer on `BR2-R1` (`G0/0`, `G0/1`, `G0/2`).
3. Intentionally misconfigure `PC1`'s mask to `/16` and observe in Simulation Mode that `PC1` sends an ARP Request for a remote subnet instead of its gateway; then fix the mask to `/26`.

## Quiz

### Quiz 10 — VLSM, summaries and faults

1. When designing a VLSM addressing plan, in what order should you allocate subnets?
   - A. Alphabetically by department name
   - B. Smallest subnet (`/30`) first
   - C. Largest host requirement first
   - D. Random order
2. What is the tightest summary route covering `172.16.8.0/24`, `172.16.9.0/24`, `172.16.10.0/24`, and `172.16.11.0/24`?
   - A. `172.16.8.0/21`
   - B. `172.16.8.0/22`
   - C. `172.16.8.0/23`
   - D. `172.16.0.0/16`
3. A PC (`10.10.10.25/24`) can ping `10.10.10.30` on its VLAN, but cannot ping `10.10.30.50` in another VLAN. Which misconfiguration is most likely on the PC?
   - A. Unplugged Ethernet cable
   - B. Wrong default gateway IP
   - C. Duplicate VLAN ID
   - D. Bad SFP transceiver
4. What happens if you try to assign `10.30.0.129/25` to `G0/1` when `G0/0` already has `10.30.0.1/24` on a Cisco router?
   - A. IOS automatically shrinks `G0/0` to `/25`
   - B. IOS rejects the command with an overlap error
   - C. Both interfaces form an EtherChannel
   - D. The router enables NAT automatically

### Quiz 10 — Answer key and explanations

1. **C** — Allocating largest blocks first keeps every smaller block naturally aligned on valid boundaries.
2. **B** — Four contiguous `/24` networks starting on a multiple of 4 (`8`) summarize cleanly to `/22`.
3. **B** — Successful local ping rules out L1/L2 and basic IP; inability to reach remote subnets points directly to the default gateway (or overly short mask).
4. **B** — A Cisco router forbids overlapping subnets across routed interfaces in the same VRF.
