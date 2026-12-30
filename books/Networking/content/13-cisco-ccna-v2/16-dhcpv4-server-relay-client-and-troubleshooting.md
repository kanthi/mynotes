# Lesson 16 — DHCPv4: Server, Relay, Client and Troubleshooting

## Why this matters on the exam

DHCPv4 server pools, excluded addresses, `ip helper-address` relay configuration, and `show ip dhcp binding` / `conflict` troubleshooting are core Domain 1 & 4 configure-and-verify skills.

## DORA: four messages

A client without an IP obtains a lease over **UDP 68 (client) ↔ UDP 67 (server)** in four steps (**DORA**):
1. **Discover (Broadcast `255.255.255.255`):** Client asks *"Is there a DHCP server?"*
2. **Offer:** Server proposes an IP, mask, gateway, DNS, and lease duration.
3. **Request (Broadcast):** Client accepts one server's offer (broadcast so any other DHCP servers withdraw their offers).
4. **Acknowledge (ACK):** Server commits the lease and records it in the binding table.

## Leases

Leases expire if not renewed. At **T1 (50% of lease time)**, the client unicasts a `DHCP Request` to renew. If the server does not reply by **T2 (87.5%)**, the client broadcasts a `DHCP Request` to any available DHCP server.

## Options

Beyond IP and mask, DHCP delivers configuration via **Options**: Option 3 (Default Router), Option 6 (DNS Servers), Option 15 (Domain Name), Option 43 (WLC IP for Cisco LAPs), and Option 150 (TFTP server for Cisco IP phones).

## IOS XE as a DHCP server

Always configure **excluded addresses first** (global config!) so the router never hands out gateways, switches, or printers:

```cisco
BR1-R1(config)# ip dhcp excluded-address 10.20.10.1 10.20.10.20
BR1-R1(config)# ip dhcp pool BR1-USERS
BR1-R1(dhcp-config)# network 10.20.10.0 255.255.255.0
BR1-R1(dhcp-config)# default-router 10.20.10.1
BR1-R1(dhcp-config)# dns-server 10.10.30.10
BR1-R1(dhcp-config)# domain-name netco.local
BR1-R1(dhcp-config)# lease 1
```

## The relay: when the server is elsewhere

Because routers drop Layer 2/Layer 3 broadcasts (`255.255.255.255`), a centralized DHCP server in VLAN 30 (`10.10.30.10`) cannot hear Discover broadcasts from VLAN 10 (`10.10.10.0/24`). Configure **`ip helper-address`** on the **client-facing router interface or SVI**:

```cisco
HQ-DIST1(config)# interface vlan 10
HQ-DIST1(config-if)# ip address 10.10.10.1 255.255.255.0
HQ-DIST1(config-if)# ip helper-address 10.10.30.10
```
The relay converts the client's broadcast into a **unicast** packet to `10.10.30.10` and stamps its own interface IP (`10.10.10.1`) in the **`giaddr`** field so the server knows which subnet pool to draw from.

## IOS XE as a DHCP client

For an ISP WAN interface that receives a dynamic IP:
```cisco
BR1-R1(config)# interface g0/1
BR1-R1(config-if)# ip address dhcp
BR1-R1(config-if)# no shutdown
```

## Troubleshoot in the right order

Check `show ip dhcp binding`, `show ip dhcp pool`, and `show ip dhcp conflict`:
- **Fault 1: the forgotten relay:** `ip helper-address` missing or placed on the server-facing interface instead of the **client-facing** interface.
- **Fault 2: the empty pool:** `show ip dhcp pool` shows `Leased addresses` equal to `Total addresses` (pool exhaustion—often caused by long lease timers on guest Wi-Fi).
- **Fault 3: the conflict:** Before offering an IP, IOS pings it; if a statically configured host replies, IOS logs the IP in `show ip dhcp conflict` and refuses to lease it until cleared (`clear ip dhcp conflict *`).

### Use case: no addresses on Saturday afternoon

NetCo's retail showroom guest Wi-Fi (`10.10.50.0/24`) stops handing out IPs every Saturday at 2 PM. `show ip dhcp pool` shows 240/240 leased addresses—the lease duration was left at **7 days** even though shoppers stay 20 minutes. Shortening the guest pool to `lease 0 2` (2 hours) immediately solves pool exhaustion.

## Summary

DHCPv4 automates host addressing via DORA, scales across routed VLANs with `ip helper-address`, and is verified via binding, pool, and conflict tables.

## Key Takeaways

- Always place **`ip helper-address <DHCP-server-IP>`** on the **client-facing** router interface/SVI.
- Configure `ip dhcp excluded-address` in **global config**, outside the pool.
- Shorten DHCP lease timers on high-turnover guest Wi-Fi subnets to prevent pool exhaustion.

## Exercise

### Exercise 16 — DHCP for a branch and for headquarters

1. In Packet Tracer, configure `BR1-R1` as a local IOS DHCP server for `10.20.10.0/24` (excluding `.1–.20`).
2. At HQ, place a DHCP Server (`10.10.30.10`) on VLAN 30 and configure `ip helper-address 10.10.30.10` on `HQ-R1 G0/0.10` (VLAN 10).
3. Set PCs in both subnets to DHCP and verify leases with `show ip dhcp binding` and `ipconfig`.

## Quiz

### Quiz 16 — DHCPv4

1. On which interface must `ip helper-address` be configured?
   - A. The interface facing the DHCP server
   - B. The interface facing the DHCP clients
   - C. Loopback0
   - D. The WAN interface toward the ISP
2. Which field inside a relayed DHCP Discover tells the remote DHCP server which subnet pool to allocate from?
   - A. `chaddr`
   - B. `giaddr` (Gateway IP Address)
   - C. `TTL`
   - D. `DSCP`
3. What are the four DORA messages in exact order?
   - A. Discover, Offer, Request, Acknowledge
   - B. Discover, Request, Offer, Acknowledge
   - C. Offer, Discover, Request, Acknowledge
   - D. Request, Offer, Discover, Acknowledge
4. A guest Wi-Fi `/24` subnet runs out of IPs every afternoon despite only 80 active guests. What is the best fix?
   - A. Increase the DHCP lease timer from 1 hour to 7 days
   - B. Decrease the DHCP lease timer (e.g., to 1–2 hours)
   - C. Disable `ip helper-address`
   - D. Enable `ip address dhcp` on all switches

### Quiz 16 — Answer key and explanations

1. **B** — The router must intercept the client's broadcast on the **client-facing** interface/SVI and relay it as unicast to the DHCP server.
2. **B** — The relay agent populates `giaddr` with its client-facing interface IP, allowing the server to match the right scope.
3. **A** — Discover → Offer → Request → Acknowledge.
4. **B** — Long lease timers hold IPs for departed guests; shortening the lease frees addresses quickly.
