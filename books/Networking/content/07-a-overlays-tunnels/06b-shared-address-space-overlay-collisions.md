---
title: Shared Address Space (100.64.0.0/10), CGNAT and Overlay Address Collisions
---

# Shared Address Space (100.64.0.0/10), CGNAT and Overlay Address Collisions

**RFC 6598** reserved `100.64.0.0/10` (`100.64.0.0` – `100.127.255.255`, 4,194,304 addresses) as **Shared Address Space** for ISP Carrier-Grade NAT (CGNAT). By giving ISPs a dedicated range outside RFC 1918 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), subscriber home routers could use RFC 1918 internally while receiving a `100.64.x.x` WAN address without overlapping.

In 2025–2026, however, `100.64.0.0/10` is no longer exclusive to ISP CGNAT. Mesh VPNs, zero-trust clients, cloud providers, and container overlays all allocate from `100.64.0.0/10` simultaneously—creating multi-layer address collisions on endpoints and gateways.

## Where `100.64.0.0/10` Collisions Happen Today

| Consumer | Typical Allocation | Conflict Scenario |
| :--- | :--- | :--- |
| **ISP / Mobile CGNAT** | `100.64.0.0/10` on WAN (`eth0`/`wwan0`) | Assigned to residential fiber, 5G/LTE, Starlink (`100.64.0.0/10`) |
| **Tailscale / Headscale** | `100.64.0.0/10` (`100.64.0.1`–`100.127.255.254`) | Collides with ISP CGNAT gateway or another mesh VPN |
| **NetBird / Nebula / ZeroTier** | Often `100.64.0.0/10` or `100.x` defaults | Running two overlay clients on one host overlaps `/10` routes |
| **AWS EKS / Cloud Secondary CIDRs** | `100.64.0.0/10` for Pod IPs (avoiding VPC RFC 1918) | Cloud workload pods overlap Tailscale node IPs |
| **Cloudflare WARP / Corporate SASE** | `100.96.0.0/12` (inside `100.64.0.0/10`) | Corporate SASE client hijacks or drops Tailscale peer traffic |

## How Longest-Prefix Match Breaks Connectivity

When a host connects to Starlink or a 5G hotspot (receiving `100.64.x.x` on `wlan0`) while also running Tailscale (`100.64.0.0/10` on `tailscale0`), the routing table contains overlapping entries:

```text
100.64.0.0/10   dev tailscale0   proto kernel  (prefix len 10)
100.64.0.0/12   dev wlan0        proto dhcp    (prefix len 12 - ISP CGNAT subnet)
100.64.0.1      via wlan0                      (CGNAT default gateway)
```

1. **ISP subnet shadows Tailscale peers**: Because `/12` (or `/16`–`/24` from the ISP DHCP lease) is longer than Tailscale's `/10`, any Tailscale peer whose IP falls inside the ISP's `100.64.0.0/12` block is routed out `wlan0` in cleartext toward the ISP instead of entering `tailscale0`.
2. **Tailscale `/32` host routes shadow the CGNAT gateway**: Tailscale installs `/32` routes for active peers (`100.64.0.1/32 dev tailscale0`), which can shadow the ISP's CGNAT DNS resolver or gateway if they share the exact IP.
3. **Policy routing loops**: If an overlay's own encrypted UDP packets target a STUN/relay server or underlay gateway inside `100.64.0.0/10`, misconfigured `ip rule` priorities can route the tunnel's underlay traffic back into the tunnel interface.

Diagnose active overlaps immediately with `ip route get`:

```bash
ip route show | grep -E '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.'
ip route get 100.64.0.1
ip rule show
```

## Production Solutions for Overlay Address Collisions

### 1. Isolate Underlay vs. Overlay with Policy Routing (`fwmark`)

Modern mesh clients (like Tailscale's `tailscaled` with `fwmark 0x80000`) use `ip rule` tables so tunnel traffic and physical-interface traffic are separated by socket mark rather than fighting inside the `main` table.

```bash
# Inspect Tailscale's policy routing table (table 52 on Linux)
ip rule show
ip route show table 52
```

Ensure `tailscaled` or your WireGuard unit sets `fwmark` on its underlay socket so ISP CGNAT routes in `main` only handle marked underlay packets, while overlay traffic matches table `52`.

### 2. IPv6 ULA (`fd00::/8`) as the Collision-Free Escape Hatch

IPv4's `100.64.0.0/10` only provides 4M addresses and is heavily contended. Assigning **IPv6 Unique Local Addresses (ULA)** from a randomly generated `/48` inside `fd00::/8` ([RFC 4193](https://datatracker.ietf.org/doc/html/rfc4193)) gives $2^{40}$ (~1.1 trillion) possible `/48` prefixes—making accidental collision across ISPs, clouds, and overlays mathematically negligible.

- Tailscale assigns every node a deterministic `fd7a:115c:a1e0::/48` ULA alongside its `100.x` IPv4 address.
- Preferring the overlay's `fd7a:...` AAAA records for internal service-to-service traffic completely bypasses IPv4 `100.64.0.0/10` and RFC 1918 collisions.

### 3. Stateless 1:1 NAT (`NETMAP`) and 4via6 for Overlapping Sites

When two merged companies or branch sites both use `192.168.1.0/24` (or an EKS cluster uses `100.64.0.0/16` while Tailscale uses `100.64.0.0/10`), you cannot route the overlapping prefix directly. Map the colliding subnet to a non-overlapping virtual range at the site gateway using stateless `nftables` `netmap` (or Tailscale's **4via6** IPv6-to-IPv4 translation):

```nft
# Map remote overlapping 192.168.1.0/24 <-> virtual 10.201.1.0/24 on the tunnel interface
table ip site_nat {
  chain prerouting {
    type nat hook prerouting priority dstnat; policy accept;
    iifname "wg0" ip daddr 10.201.1.0/24 dnat ip prefix to ip daddr map { 10.201.1.0/24 : 192.168.1.0/24 }
  }

  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    oifname "wg0" ip saddr 192.168.1.0/24 snat ip prefix to ip saddr map { 192.168.1.0/24 : 10.201.1.0/24 }
  }
}
```

Every host `.X` in `192.168.1.0/24` maps deterministically 1:1 to `10.201.1.X` with zero connection-tracking state per host translation.

### 4. Partition `100.64.0.0/10` Explicitly Across Internal Overlays

If you run self-hosted overlays (Headscale, NetBird, Nebula) alongside Kubernetes Pod CIDRs:

- Carve non-overlapping `/14` or `/16` blocks out of `100.64.0.0/10` in your IPAM registry (e.g., `100.64.0.0/14` for mesh VPN, `100.68.0.0/14` for K8s Pods, `100.72.0.0/14` for corporate SASE).
- Avoid assigning `100.64.0.0/16` to internal clusters if users connect from CGNAT ISPs that commonly allocate from the bottom of the `/10` block.

## Failure Modes

- **ISP CGNAT `/12` silently swallowing mesh peers**: Users on cellular/Starlink can reach some Tailscale peers (`100.100.x.x`) while others (`100.65.x.x`) time out. Check `ip route get <peer-ip>` to see if `wlan0`/`wwan0` stole the route via a longer `/12` or `/16` prefix.
- **DNS returning `100.64.x.x` inside a dual-overlay environment**: If Split DNS resolves a service to `100.64.10.5` belonging to Overlay A while Overlay B holds a `/12` route in a higher-priority `ip rule`, packets go to the wrong overlay. Use IPv6 ULA (`fd00::/8`) or distinct `/16` allocations per overlay.
- **Port exhaustion on CGNAT + Overlay NAT**: Remember that ISP CGNAT already shares one public IPv4 across dozens of subscribers; see [NAT Traversal, STUN, and Hole Punching](08-nat-traversal-stun-hole-punching.md) for why symmetric/hard CGNAT forces relays (DERP/TURN) unless IPv6 underlay connectivity is available.
