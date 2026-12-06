---
title: Head Office and Branch Office
---

# Head Office and Branch Office

Connecting a Head Office LAN and a Branch Office LAN onto a single Layer 2 broadcast domain places hosts in both buildings on the same Ethernet subnet over an encrypted WAN underlay. Stacking **VXLAN** ([RFC 7348](https://datatracker.ietf.org/doc/html/rfc7348)) on top of a **Tailscale / WireGuard** mesh (`tailscale0`) gives both sites an encrypted, NAT-traversed underlay (`100.64.0.0/10`) without static public IPs or port forwarding.

![Head office and branch office on one VXLAN segment](../../images/diagram-tailscale-vxlan-sites.svg)

## When to Extend Layer 2 vs. Route Layer 3

Layer 3 routing (via Tailscale subnet routers or BGP over WireGuard) is the right default for nearly all multi-site networks because it isolates broadcast domains, avoids cross-WAN ARP storms, and allows independent IP addressing. Extend Layer 2 across sites **only** when an application strictly requires a single broadcast domain:

- Legacy industrial, broadcast-TV, or lab appliances relying on link-local multicast/broadcast discovery (mDNS, SSDP, BACnet, Dante) that cannot use an mDNS reflector.
- Hardware licensing dongles or appliances hardcoded to verify L2 adjacency.
- Temporary live VM migration between two small hypervisor hosts during a site move.

> [!WARNING]
> Extending Layer 2 across a WAN couples both sites into a single failure domain. A broadcast storm, rogue DHCP server, or Spanning Tree topology change at the branch immediately impacts the head office.

## Double-Encapsulation MTU Math

Stacking VXLAN inside WireGuard/Tailscale incurs **two** encapsulation layers over the public internet's `1500`-byte MTU:

1. **WireGuard / Tailscale outer overhead**: `20` B IPv4 (or `40` B IPv6) + `8` B UDP + `32` B WireGuard header/MAC/tag = **60 bytes** (IPv4) or **80 bytes** (IPv6). Tailscale sets `tailscale0` MTU to **`1280`** bytes by default for conservative path safety across arbitrary PPPoE/cellular links.
2. **VXLAN overhead**: `14` B inner Eth + `20` B outer IPv4 + `8` B UDP + `8` B VXLAN = **50 bytes** (excluding outer Eth, which `tailscale0` as a L3 TUN device does not carry—meaning `36` bytes of IP/UDP/VXLAN + `14` bytes inner Eth = `50` bytes inside `tailscale0`).

| Underlay Path | `tailscale0` MTU | VXLAN Overhead | Max Inner Payload MTU |
| :--- | :--- | :--- | :--- |
| Tailscale default (`1280` B) | 1280 B | 50 B | **1230 B** |
| Tuned WireGuard IPv4 (`1440` B) | 1440 B | 50 B | **1390 B** |
| Tuned WireGuard IPv6 (`1420` B) | 1420 B | 50 B | **1370 B** |

Because standard LAN hosts expect a `1500`-byte MTU and will not know about the WAN VXLAN tunnel, you must either:

- **Clamp TCP MSS** on traffic traversing the bridge (`nftables` `tcp option maxseg size set 1190` for `1230` B MTU), **and**
- Advertise a lower interface MTU (`1230` or `1370`) via DHCP Option 26 / IPv6 RA, or accept IPv4 outer fragmentation on `tailscale0` (with `df unset` on the VXLAN device, at a CPU/reordering penalty).

## Gateway Configuration: VXLAN over `tailscale0`

Assume Head Office gateway has Tailscale IP `100.64.10.1` (`eth1` on local LAN) and Branch Office gateway has Tailscale IP `100.64.20.1` (`eth1` on branch LAN).

### Head Office Gateway (`100.64.10.1`)

```bash
# Create bridge combining local LAN NIC (eth1) and VXLAN tunnel
ip link add br-lan type bridge
ip link set br-lan up
ip link set eth1 master br-lan

# VXLAN VNI 4200 over tailscale0 (MTU 1230 matches tailscale0 1280 - 50)
ip link add vxlan4200 type vxlan \
  id 4200 \
  local 100.64.10.1 \
  remote 100.64.20.1 \
  dev tailscale0 \
  dstport 4789 \
  mtu 1230

ip link set vxlan4200 master br-lan
ip link set vxlan4200 up
```

### Branch Office Gateway (`100.64.20.1`)

```bash
ip link add br-lan type bridge
ip link set br-lan up
ip link set eth1 master br-lan

ip link add vxlan4200 type vxlan \
  id 4200 \
  local 100.64.20.1 \
  remote 100.64.10.1 \
  dev tailscale0 \
  dstport 4789 \
  mtu 1230

ip link set vxlan4200 master br-lan
ip link set vxlan4200 up
```

For more than two sites, omit `remote <ip>` and add each peer with `bridge fdb append 00:00:00:00:00:00 dev vxlan4200 dst <tailscale-ip>`.

## Protecting the WAN Link with Bridge Filtering

Unfiltered L2 bridges leak DHCP offers, Spanning Tree BPDUs, and unnecessary broadcast chatter across the WAN. Apply an `nftables` `bridge` table on both gateways to drop rogue DHCP responses and STP BPDUs from crossing `vxlan4200`:

```nft
table bridge wan_vxlan_guard {
  chain forward {
    type filter hook forward priority filter; policy accept;

    # Block STP BPDUs (01:80:c2:00:00:00) from crossing VXLAN
    oifname "vxlan4200" ether daddr 01:80:c2:00:00:00 drop
    iifname "vxlan4200" ether daddr 01:80:c2:00:00:00 drop

    # Block branch DHCP server replies from reaching Head Office (and vice versa)
    iifname "vxlan4200" udp sport 67 udp dport 68 drop
  }
}
```

## Failure Modes

- **Split-brain DHCP**: If both Head Office and Branch Office run DHCP servers on `192.168.10.0/24` without bridge filtering, clients race to accept leases from across the WAN and receive the wrong local default gateway. Block `udp sport 67` across `vxlan4200` or centralize DHCP with `ip-helper` / relay.
- **Asymmetric default gateway hairpinning**: If both sites use the same subnet (`192.168.10.0/24`) and both have a local internet router at `192.168.10.1`, ARP for `192.168.10.1` collides across sites—sending Branch internet traffic over Tailscale to Head Office's router. Keep distinct gateway IPs (e.g., `.1` at HQ, `.254` at Branch) or block ARP for `.1` across `vxlan4200`.
- **Silent large-packet stalls**: Leaving `vxlan4200` at `mtu 1500` over `tailscale0` (`mtu 1280`) causes `DF`-marked frames to drop silently unless `df unset` is configured or TCP MSS clamping is active. Verify with `ping -M do -s 1200` across sites.
- **L2 loops**: Never connect two VXLAN gateways between the same two sites without STP/EVPN loop prevention; a dual-gateway bridge without STP creates an instant broadcast storm that saturates the WAN uplink.
