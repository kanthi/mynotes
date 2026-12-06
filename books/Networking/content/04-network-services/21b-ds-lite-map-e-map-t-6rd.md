---
title: 'IPv4 as a Service over IPv6: DS-Lite, MAP-E, MAP-T and 6rd'
---
# IPv4 as a Service over IPv6: DS-Lite, MAP-E, MAP-T and 6rd

Public IPv4 exhaustion forced ISPs to stop running dual-stack across their access and aggregation networks. Maintaining two routing tables, two ACL sets, and two monitoring stacks across millions of subscribers is expensive when IPv6 already carries the majority of traffic. **IPv4-as-a-Service (IPv4aaS)** lets the ISP run an **IPv6-only** core while delivering IPv4 connectivity to Customer Premises Equipment (CPE) routers.

Three IPv4aaS architectures dominate modern ISP deployments—**DS-Lite**, **MAP-E**, and **MAP-T**—alongside an older transition protocol running in the opposite direction, **6rd**.

## Architectural Comparison

| Protocol | RFC | Core Network | Data-Plane Mechanism | ISP Border State | Port Sharing | MTU Overhead |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **DS-Lite** | 6333 | IPv6-only | IPv4-in-IPv6 tunnel (`proto 4`) | **Stateful** (AFTR CGNAT) | Dynamic per-flow | +40 bytes |
| **MAP-E** | 7597 | IPv6-only | IPv4-in-IPv6 tunnel (`proto 4`) | **Stateless** (BR) | Static PSID | +40 bytes |
| **MAP-T** | 7599 | IPv6-only | Stateless header translation | **Stateless** (BR) | Static PSID | +20 bytes |
| **6rd** | 5969 | IPv4-only | IPv6-in-IPv4 tunnel (`proto 41`) | **Stateless** (6rd BR) | N/A (provides IPv6) | +20 bytes |

> [!NOTE]
> **6rd (IPv6 Rapid Deployment)** solves the reverse problem: delivering IPv6 over a legacy **IPv4-only** ISP network by encoding the CPE's public IPv4 address into a delegated IPv6 prefix. It is largely legacy in 2026 as access networks have moved to native IPv6 or IPv4aaS.

## DS-Lite (Dual-Stack Lite)

**DS-Lite** (RFC 6333) removes IPv4 from both the ISP core and the CPE's WAN interface.

1. The CPE (**B4**, Basic Bridging BroadBand element) receives only an IPv6 prefix/address on its WAN and learns the ISP's **AFTR** (Address Family Transition Router) IPv6 address via DHCPv6 option 64 (`OPTION_AFTR_NAME`).
2. The CPE runs **no NAT44** locally. Instead, it assigns `192.0.0.2/29` to its virtual tunnel interface and encapsulates every subscriber IPv4 packet inside an IPv6 packet (`Next Header = 4`, IP-in-IP) addressed to the AFTR.
3. The **AFTR** decapsulates the IPv4 packet and performs **stateful CGNAT** (mapping `(B4 IPv6, private IPv4, src port)` $\leftrightarrow$ `(public IPv4, translated port)`).

**Trade-offs:** DS-Lite requires zero public IPv4 planning per subscriber and is simple on the CPE, but the AFTR must maintain massive stateful translation tables, log per-session port bindings for legal compliance, and handle failover state sync.

## MAP-E and MAP-T: Stateless Algorithmic Sharing

**MAP** (Mapping of Address and Port) eliminates stateful CGNAT at the ISP Border Relay (BR). Instead of dynamically allocating ports per flow, the ISP assigns each CPE a **shared public IPv4 address** and a deterministic slice of TCP/UDP ports called a **PSID (Port Set Identifier)**.

Both the CPE and the ISP Border Relay compute the exact same mapping algorithmically from two rules delivered via DHCPv6 (Option 94/95):

- **Basic Mapping Rule (BMR):** Maps the CPE's delegated IPv6 prefix to its shared IPv4 address and PSID. For example, with a `16:1` sharing ratio (`4` PSID bits), each subscriber receives ~4,096 ports (excluding system ports `0–1023`), and the CPE's IPv6 address embeds both the 32-bit IPv4 address and the 4-bit PSID.
- **Forwarding Mapping Rule (FMR):** Enables direct CPE-to-CPE traffic across the IPv6 network without hairpining through the Border Relay.

The CPE performs **local NAPT44**, constrained strictly to its allocated port ranges.

### MAP-E (Encapsulation) vs. MAP-T (Translation)

- **MAP-E (RFC 7597):** The CPE encapsulates the NAPTed IPv4 packet inside an IPv6 packet (`Next Header = 4`) toward the Border Relay. The BR decapsulates it—requiring **zero per-flow state** because the PSID inside the IPv6 source address already guarantees non-overlapping ports across subscribers.
- **MAP-T (RFC 7599):** Instead of encapsulating, the CPE **translates** the IPv4 header into an IPv6 header (using stateless SIIT, RFC 7915) with the Border Relay's `/96` or `/64` prefix, and the BR translates it back to IPv4.

**Why operators prefer MAP-T over MAP-E:**
- Saves 20 bytes per packet (no inner IPv4 header), reducing fragmentation on 1500-byte Ethernet links.
- Exposes L4 TCP/UDP ports directly in the outer IPv6 packet, allowing standard L3/L4 ECMP hashing, hardware offload, and telemetry without deep packet inspection.

> [!IMPORTANT]
> Because MAP-E and MAP-T are **stateless** at the Border Relay, the ISP does not need to log individual subscriber connections—the subscriber's `(Public IPv4, Port)` maps mathematically to a single customer's delegated IPv6 prefix.

## Inspecting IPv4aaS on Linux and OpenWrt

On a Linux/OpenWrt CPE, DS-Lite uses an `ip6tnl` interface, while MAP-E/MAP-T use `map` packages (`map-t` / `nat46` kernel module or `jool_siit`).

```bash
# Inspect a DS-Lite IPv4-in-IPv6 tunnel interface on Linux
ip -d link show dev dslite0
# Output includes: ip6tnl remote 2001:db8:aftr::1 local 2001:db8:cpe::1 encaplimit none

# Capture encapsulated IPv4-in-IPv6 packets on the WAN interface (proto 4 inside IPv6)
sudo tcpdump -ni eth0 'ip6 and proto 4' -c 5
```

For MAP-T using `jool_siit` on Linux, inspect the Explicit Address Mapping Table (EAMT) and translation rules:

```bash
# Verify SIIT / MAP-T translation state
sudo jool_siit -i "mapt" eamt display
```

Verify your CPE's allocated MAP port ranges by checking the `nftables` / `iptables` `SNAT` `--to-source` port-set rules:

```bash
sudo nft list table inet fw4 | grep -E 'snat|masquerade|psid'
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **MTU / fragmentation drops** | Large downloads or TLS handshakes stall over DS-Lite/MAP-E | 40-byte IPv4-in-IPv6 header pushes 1500B frames to 1540B over 1500B WAN | Clamp TCP MSS to `1400`–`1420` (or `1360` over PPPoE) on the CPE; permit ICMPv6 `Packet Too Big` |
| **Port exhaustion on MAP** | Browser tabs fail to open simultaneously; `EADDRNOTAVAIL` | High sharing ratio (e.g., 64:1 = ~1,000 ports) exhausted by torrents or telemetry | Lower sharing ratio (16:1 or 8:1), shorten CPE NAT `TIME_WAIT`/UDP timeouts |
| **Portless protocols fail** | GRE, IPsec ESP, or raw ICMP fails over MAP-E/MAP-T | MAP routes return traffic by TCP/UDP port (PSID); GRE/ESP have no ports | Use UDP-encapsulated IPsec (NAT-T, UDP/4500) or native IPv6 tunnels |
| **AFTR asymmetric / state drop** | Connections reset randomly under DS-Lite | ECMP across multiple AFTRs without session sync or consistent B4 hashing | Hash B4 traffic deterministically by outer IPv6 source to a primary AFTR |
