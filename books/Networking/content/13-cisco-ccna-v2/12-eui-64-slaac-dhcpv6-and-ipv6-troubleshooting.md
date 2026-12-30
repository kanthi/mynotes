# Lesson 12 — EUI-64, SLAAC, DHCPv6 and IPv6 Troubleshooting

## Why this matters on the exam

CCNA tests Modified EUI-64 bit-flipping math, Neighbor Discovery (RS/RA/NS/NA), RA `M` and `O` flags, `ipv6 unicast-routing`, and diagnosing hosts stuck with only `fe80::` addresses.

## Four messages replace ARP and more

IPv6 replaces IPv4 ARP with **Neighbor Discovery Protocol (NDP)** using four ICMPv6 messages:
- **Router Solicitation (RS, Type 133):** Host asks `ff02::2` *"Any IPv6 routers on this link?"*
- **Router Advertisement (RA, Type 134):** Router announces `/64` prefix, default gateway (`fe80::`), MTU, and `M`/`O` flags to `ff02::1`.
- **Neighbor Solicitation (NS, Type 135):** Resolves an IPv6 address to a MAC address (replaces ARP Request) and performs **Duplicate Address Detection (DAD)**.
- **Neighbor Advertisement (NA, Type 136):** Replies with MAC address (replaces ARP Reply).

## SLAAC: the PC builds its own address

With **Stateless Address Autoconfiguration (SLAAC)**, a host hears the `/64` prefix in the router's RA, appends a 64-bit Interface ID (either **Modified EUI-64** or a privacy/random ID), verifies uniqueness via DAD, and installs the router's `fe80::` source as its default gateway.

## Modified EUI-64: an ID from the MAC address

To convert a 48-bit MAC into a 64-bit Interface ID:
1. Split the MAC in half and insert **`FFFE`** in the middle.
2. Invert (flip) the **7th bit** from the left (the Universal/Local bit, value `2` in the second hex digit of the first byte).

### Worked example: `0050.56a1.1b2c`

1. Split and insert `FFFE`: `0050:56ff:fea1:1b2c`.
2. First byte is `00` (`0000 0000`). Flip the 7th bit → `0000 0010` = `02`.
3. Result: **`0250:56ff:fea1:1b2c`**.

### Second example: `3c22.fb7a.91d0`

1. Split and insert `FFFE`: `3c22:fbff:fe7a:91d0`.
2. First byte is `3c` (`c` = `1100`). Flip the 7th bit (the `2` bit) → `1110` = `e` → `3e`.
3. Result: **`3e22:fbff:fe7a:91d0`**.

## Who gives what: the flags M and O

| Method | RA `A` (Autonomous) | RA `O` (Other) | RA `M` (Managed) | How Host Gets IP & DNS |
|---|---|---|---|---|
| **Pure SLAAC (RDNSS)** | `1` | `0` | `0` | IP + DNS from RA |
| **Stateless DHCPv6** | `1` | `1` | `0` | IP from SLAAC; DNS/domain from DHCPv6 server |
| **Stateful DHCPv6** | `0` | `0` or `1` | `1` | IP + DNS from DHCPv6 server; gateway still from RA |

## Configure IPv6 on IOS XE

```cisco
HQ-R1(config)# ipv6 unicast-routing
HQ-R1(config)# interface g0/0
HQ-R1(config-if)# ipv6 address 2001:db8:cafe:10::1/64
HQ-R1(config-if)# ipv6 address fe80::1 link-local
HQ-R1(config-if)# no shutdown
```
Without **`ipv6 unicast-routing`**, a Cisco router will **neither route IPv6 packets nor send Router Advertisements (RAs)**!

## Verify

- `show ipv6 interface brief` — shows both `fe80::` and GUA addresses.
- `show ipv6 interface g0/0` — shows joined multicast groups (`FF02::2`), ND timers, and `M`/`O` flags.
- `show ipv6 neighbors` — IPv6 equivalent of `show ip arp`.

## Two faults and their signs

### Fault 1: only `fe80` addresses
PCs show `fe80::` but no `2001:db8:...` Global Unicast Address. Almost always caused by forgetting **`ipv6 unicast-routing`** on the router, `ipv6 nd ra suppress`, or a `/64` prefix mismatch.

### Fault 2: a duplicate address
DAD (NS with source `::`) receives an NA reply from another node already using that address. The interface marks the address `[DUPLICATE]` in `show ipv6 interface` and refuses to use it.

### Use case: a conference with addresses but no way out

Attendees at NetCo's conference room receive valid `2001:db8:cafe:50::` addresses from a stateful DHCPv6 server, yet cannot ping off-subnet destinations. Why? Stateful DHCPv6 **does not provide a default gateway**—the gateway always comes from the router's **RA**. Someone had suppressed RAs on VLAN 50. Re-enabling RAs restores default gateways immediately.

## Summary

IPv6 autoconfiguration relies on ICMPv6 NDP (RS/RA/NS/NA), Modified EUI-64, and `ipv6 unicast-routing` on routers.

## Key Takeaways

- Modified EUI-64: insert `FFFE` in the middle of the MAC and flip bit 7 (`XOR 0x02` on the first byte).
- **`ipv6 unicast-routing`** is mandatory on Cisco routers to forward IPv6 and transmit RAs.
- Even with **Stateful DHCPv6** (`M=1`), hosts still learn their **default gateway from the router's RA**.

## Exercise

### Exercise 12 — PCs without a global IPv6 address

1. In Packet Tracer, connect `PC1` to `HQ-R1 G0/0`. Configure `2001:db8:cafe:10::1/64` on `G0/0` and set `PC1` to **IPv6 Auto Config (SLAAC)**—intentionally **omitting** `ipv6 unicast-routing` first.
2. Observe that `PC1` only has an `fe80::` address.
3. Add `ipv6 unicast-routing` on `HQ-R1`, toggle `PC1` Auto Config, and verify `PC1` receives a `2001:db8:cafe:10::/64` GUA and gateway `fe80::...`, then check `show ipv6 neighbors` on `HQ-R1`.

## Quiz

### Quiz 12 — IPv6 assignment

1. What is the Modified EUI-64 Interface ID for MAC address `0050.56a1.1b2c`?
   - A. `0050:56ff:fea1:1b2c`
   - B. `0250:56ff:fea1:1b2c`
   - C. `0250:56fe:ffa1:1b2c`
   - D. `0050:56a1:fffe:1b2c`
2. Which RA flag combination tells a host to build its own IP via SLAAC while fetching DNS servers from DHCPv6?
   - A. `M=1, O=0`
   - B. `M=0, O=1` (with `A=1`)
   - C. `M=0, O=0`
   - D. `M=1, O=1` (with `A=0`)
3. PCs on VLAN 10 have only `fe80::` link-local addresses even though `G0/0` on `HQ-R1` has `2001:db8:cafe:10::1/64` configured and is `up/up`. What command is most likely missing on `HQ-R1`?
   - A. `ip routing`
   - B. `ipv6 unicast-routing`
   - C. `ipv6 enable`
   - D. `no ip domain-lookup`
4. Which ICMPv6 message performs Duplicate Address Detection (DAD)?
   - A. Router Solicitation (RS)
   - B. Router Advertisement (RA)
   - C. Neighbor Solicitation (NS)
   - D. Echo Request

### Quiz 12 — Answer key and explanations

1. **B** — Insert `FFFE` in the middle (`0050:56ff:fea1:1b2c`) and flip bit 7 (`00` → `02`).
2. **B** — Stateless DHCPv6 uses SLAAC (`A=1, M=0`) for the IPv6 address and `O=1` (Other) for DNS/options.
3. **B** — Without `ipv6 unicast-routing`, Cisco routers do not send Router Advertisements.
4. **C** — A host sends a Neighbor Solicitation (NS) with source `::` targeting its tentative IPv6 address to verify no other node owns it.
