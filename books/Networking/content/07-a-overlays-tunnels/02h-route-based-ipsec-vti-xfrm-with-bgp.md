---
title: 'Route-Based IPsec: XFRM Interfaces, VTI and eBGP Failover'
---

# Route-Based IPsec: XFRM Interfaces, VTI and eBGP Failover

Policy-based IPsec (traffic selectors in `ip xfrm policy`) binds encryption directly to static source/destination CIDR pairs. Every time a new subnet is added—or when you want active-active ECMP or sub-second failover across two redundant WAN uplinks—you have to update IKEv2 traffic selectors on both sides.

**Route-based IPsec** decouples routing from cryptography. The kernel binds an `xfrm` (or legacy `vti`) virtual network interface to a `0.0.0.0/0` (and `::/0`) Child SA via a numeric identifier (`if_id`). Any packet the Linux routing table sends out of `xfrm0` is encrypted by the matching SA; any decrypted packet arriving on that SA enters the kernel as if it arrived on `xfrm0`. Dynamic routing protocols like **eBGP** and **BFD** then run directly over the virtual interface.

![Route-based IPsec XFRM active-active HA topology with eBGP and BFD](../../images/diagram-ipsec-xfrm-bgp-ha.svg)

## XFRM Interfaces (`type xfrm`) vs. Legacy VTI (`type vti`)

Linux 4.19+ introduced **XFRM interfaces** (`ip link add xfrm0 type xfrm dev eth0 if_id 10`) to replace legacy VTI (`type vti`). In 2025–2026 production Linux deployments, always prefer `type xfrm` over `type vti`:

| Characteristic | XFRM Interface (`type xfrm`) | Legacy VTI (`type vti`) |
| :--- | :--- | :--- |
| **Matching Mechanism** | Explicit `if_id` (32-bit integer) on SA & policy | `fwmark` (`ikey`/`okey`) + outer IP match |
| **Dual-Stack (IPv4 + IPv6)** | Single `xfrm0` carries both IPv4 & IPv6 | Requires separate `vti` and `vti6` devices |
| **NAT-T & Dynamic Endpoints** | Works cleanly with `0.0.0.0` / roaming peers | Fragile when outer IP changes |
| **Netfilter / `nftables` Hooks** | Clean L3 interface without mark collisions | `fwmark` conflicts with policy routing/QoS |
| **VRF Support** | Native (`master vrf-prod`) | Limited |

## Creating XFRM Interfaces and Matching strongSwan Config

Suppose Router A (`198.51.100.1`, AS 65001) connects to Router B (`203.0.113.1`, AS 65002) over two independent ISP uplinks (`if_id 101` and `if_id 102`).

### 1. Create the Linux XFRM Interfaces

On Router A, create `xfrm101` and `xfrm102` and assign `/30` (or `/31` RFC 3021) point-to-point transit addresses:

```bash
# Uplink 1 -> xfrm101
ip link add xfrm101 type xfrm dev eth0 if_id 101
ip addr add 169.254.101.1/30 dev xfrm101
ip link set xfrm101 mtu 1400 up

# Uplink 2 -> xfrm102
ip link add xfrm102 type xfrm dev eth1 if_id 102
ip addr add 169.254.102.1/30 dev xfrm102
ip link set xfrm102 mtu 1400 up
```

> [!TIP]
> Using `169.254.x.x/30` (or `100.64.x.x/31`) for tunnel transit links keeps BGP peering addresses out of your production RFC 1918 space. Make sure to set `mtu 1400` on `xfrm*` to leave headroom for ESP + UDP NAT-T + outer IP headers.

### 2. Configure strongSwan (`swanctl.conf`)

In `/etc/swanctl/conf.d/bgp-tunnels.conf`, configure `if_id_in` and `if_id_out` to match the Linux `if_id`, and set `local_ts = 0.0.0.0/0` and `remote_ts = 0.0.0.0/0` so routing—not IPsec policies—decides what enters each tunnel:

```text
connections {
  isp1-tunnel {
    version = 2
    local_addrs  = 198.51.100.1
    remote_addrs = 203.0.113.1
    proposals = aes256gcm16-prfsha384-x25519
    dpd_delay = 10s
    dpd_timeout = 30s

    local {
      auth = pubkey
      certs = router-a.crt
      id = router-a.example.net
    }
    remote {
      auth = pubkey
      id = router-b.example.net
    }

    children {
      net-all {
        local_ts  = 0.0.0.0/0,::/0
        remote_ts = 0.0.0.0/0,::/0
        esp_proposals = aes256gcm16-x25519
        if_id_in  = 101
        if_id_out = 101
        rekey_time = 3600s
        start_action = start
      }
    }
  }
}
```

Disable strongSwan's automatic route installation in `/etc/strongswan.d/charon.conf` (`install_routes = no`) so `charon` does not inject conflicting `0.0.0.0/0` routes into the main routing table.

Load the configuration and verify the `if_id` binding in the kernel:

```bash
swanctl --load-all
ip xfrm policy show | grep -E 'if_id|dir'
```

## eBGP + BFD Over XFRM Interfaces (FRRouting)

IKEv2 Dead Peer Detection (DPD) typically takes 15–30 seconds to detect a dead path, and BGP's default hold timer is 90–180 seconds. Pairing **eBGP** with **BFD (Bidirectional Forwarding Detection)** inside FRRouting (`frr`) drops failover time below 1 second.

```text
! /etc/frr/frr.conf on Router A (AS 65001)
router bgp 65001
 bgp router-id 10.255.0.1
 bgp bestpath as-path multipath-relax
 maximum-paths 4
 neighbor 169.254.101.2 remote-as 65002
 neighbor 169.254.101.2 bfd
 neighbor 169.254.101.2 timers 10 30
 neighbor 169.254.102.2 remote-as 65002
 neighbor 169.254.102.2 bfd
 neighbor 169.254.102.2 timers 10 30
 !
 address-family ipv4 unicast
  network 10.10.0.0/16
  maximum-paths 4
 exit-address-family
!
bfd
 peer 169.254.101.2
  detect-multiplier 3
  transmit-interval 300
  receive-interval 300
 !
 peer 169.254.102.2
  detect-multiplier 3
  transmit-interval 300
  receive-interval 300
 !
!
```

With `transmit-interval 300` ms and `detect-multiplier 3`, BFD detects a broken IPsec tunnel (even if the physical `eth0` link remains up) in **900 ms** and immediately tears down the corresponding eBGP session, shifting traffic to `xfrm102`. Because `maximum-paths 4` is enabled, both tunnels carry traffic simultaneously (active-active ECMP) while healthy.

> [!NOTE]
> Verify that `bfdd` is enabled in `/etc/frr/daemons` (`bfdd=yes`) and that your host firewall allows **UDP 3784** (BFD control) and **UDP 3785** (BFD echo) on the `xfrm*` interfaces.

## Verification and Failure Modes

Inspect BGP and BFD state after bringing up both tunnels:

```bash
vtysh -c "show bgp summary"
vtysh -c "show bfd peers"
ip route show 10.20.0.0/16
```

When ECMP is active, `ip route` shows a multipath nexthop across both XFRM interfaces:

```text
10.20.0.0/16 proto bgp metric 20
        nexthop via 169.254.101.2 dev xfrm101 weight 1
        nexthop via 169.254.102.2 dev xfrm102 weight 1
```

### Common Failure Modes

1. **strongSwan `install_routes = yes` overwriting default route**: If `charon` installs `0.0.0.0/0` for `remote_ts = 0.0.0.0/0` into table 220, all host traffic—including IKEv2 UDP/500 and BGP TCP/179—is blackholed or loops into `xfrm101`. Always set `install_routes = no` in `charon.conf`.
2. **Linux `rp_filter` dropping asymmetric ECMP**: If Router A sends a flow over `xfrm101` and Router B replies over `xfrm102`, strict reverse-path filtering (`net.ipv4.conf.all.rp_filter = 1`) drops the return packets. Set `rp_filter = 2` (loose) or `0` on `xfrm*` interfaces.
3. **BGP recursive loop through the tunnel**: Never advertise the underlay WAN public IP (`203.0.113.1/32`) over BGP across the tunnel. If Router A learns a route to `203.0.113.1` via `xfrm101`, ESP outer packets will attempt to route back into `xfrm101`, collapsing the tunnel. Filter underlay prefixes with a `prefix-list` on the eBGP neighbor.
