---
title: Site Tunnels
---

# Site Tunnels

Connecting two or more private networks (sites, cloud VPCs, or branch offices) across an untrusted public internet requires an encrypted Layer 3 tunnel. In 2025–2026 production infrastructure, site-to-site connectivity converges on two kernel-native technologies: **WireGuard** (UDP-based, stateless Noise_IKpsk2 handshake, cryptokey routing) and **Route-Based IPsec (IKEv2 + ESP via XFRM/VTI)** (hardware-offloadable, FIPS-compliant, interoperable with legacy appliances). Choosing between them—and configuring routing, NAT traversal, and failover—determines whether a site link survives ISP changes and asymmetric paths without blackholing traffic.

## Protocol Selection: WireGuard vs. Route-Based IPsec vs. Overlay Mesh

| Dimension | WireGuard | Route-Based IPsec (IKEv2 + XFRM) | Mesh Overlays (Tailscale / Netbird) |
| :--- | :--- | :--- | :--- |
| **Transport** | Single UDP port (stateless datagrams) | UDP 500/4500 (IKEv2 + NAT-T) + ESP | WireGuard + coordination plane + DERP/TURN |
| **Crypto Agility** | Fixed modern suite (ChaCha20-Poly1305, Curve25519, BLAKE2s) | Negotiated (AES-GCM-256, ChaCha20, ML-KEM hybrid) | Same as WireGuard |
| **Dynamic Routing (BGP/OSPF)** | Supported over point-to-point `wg` interfaces or GRE-over-WG | Native over `xfrm` / `vti` interfaces | Managed by control plane (or subnet routers) |
| **Hardware Offload (NIC/ASIC)** | Rare (CPU SIMD / AVX-512 / NEON) | Common (AES-NI, QAT, SmartNIC ESP offload) | None |
| **NAT Traversal** | Built-in roaming + `PersistentKeepalive` | IKEv2 NAT-T (`UDP/4500`) | STUN hole punching + relay fallback |
| **Best Fit** | Linux-to-Linux, cloud VMs, homelabs, high-PPS CPU routers | Multi-vendor hardware firewalls, AWS/Azure/GCP VPNs, compliance | Dynamic endpoints behind CGNAT, zero-touch fleets |

> [!NOTE]
> Avoid legacy **policy-based IPsec** (traffic selectors bound directly to kernel SPD policies without a virtual tunnel interface) for multi-subnet or redundant site links. Policy-based tunnels cannot run BGP/OSPF for dynamic failover and frequently break when overlapping or summarized CIDRs are added. Always prefer **route-based** tunnels (`wg`, `xfrm`, or `vti`).

## Site-to-Site WireGuard Architecture

A production site-to-site WireGuard tunnel uses a dedicated `/30` or `/31` (IPv4) and `/127` (IPv6) transit subnet on the tunnel interface, combined with `AllowedIPs = 0.0.0.0/0, ::/0` when dynamic routing (BGP/OSPF) runs over the tunnel, or explicit site CIDRs when static routing is used.

### Static Site-to-Site Example (Two Linux Gateways)

Suppose Site A (`10.10.0.0/16`) connects to Site B (`10.20.0.0/16`) over `wg0`:

```ini
# Site A: /etc/wireguard/wg0.conf
[Interface]
PrivateKey = <SITE_A_PRIVATE_KEY>
Address = 172.16.255.1/31
ListenPort = 51820
MTU = 1420

[Peer]
PublicKey = <SITE_B_PUBLIC_KEY>
PresharedKey = <SHARED_PSK>
Endpoint = 198.51.100.20:51820
AllowedIPs = 172.16.255.2/31, 10.20.0.0/16
PersistentKeepalive = 25
```

```ini
# Site B: /etc/wireguard/wg0.conf
[Interface]
PrivateKey = <SITE_B_PRIVATE_KEY>
Address = 172.16.255.2/31
ListenPort = 51820
MTU = 1420

[Peer]
PublicKey = <SITE_A_PUBLIC_KEY>
PresharedKey = <SHARED_PSK>
Endpoint = 203.0.113.10:51820
AllowedIPs = 172.16.255.1/31, 10.10.0.0/16
PersistentKeepalive = 25
```

### Dynamic Routing Over Site Tunnels

When a site has redundant ISPs or multiple hub gateways, static `AllowedIPs` per subnet becomes brittle because WireGuard allows a given CIDR in `AllowedIPs` on **only one peer per interface**. To run BGP or OSPF across redundant peers:

1. Create **one WireGuard interface per peer** (`wg-hub1`, `wg-hub2`) rather than multiplexing all peers onto `wg0`.
2. Set `AllowedIPs = 0.0.0.0/0, ::/0` on each dedicated point-to-point interface (see [WireGuard Cryptokey Routing](02b-wireguard-cryptokey-routing-and-psk.md) for why this is safe on a single-peer interface).
3. Disable `wg-quick`'s automatic default-route injection (`Table = off` in `[Interface]`) so the kernel routing table is controlled solely by FRR/BIRD, not `wg-quick`.

```bash
# Verify point-to-point BGP reachability over dedicated wg-hub1
ip addr show dev wg-hub1
ip route get 10.20.1.10
```

## Forwarding, NAT Exemption, and Firewall Rules

A common site-tunnel failure occurs when the gateway's existing NAT masquerade rule rewrites site-to-site traffic before it enters the tunnel, or when `rp_filter` drops asymmetric return packets.

1. **Enable IP forwarding** on both gateways:

```bash
sysctl -w net.ipv4.ip_forward=1
sysctl -w net.ipv6.conf.all.forwarding=1
```

2. **Exempt site-to-site traffic from SNAT/Masquerade** in `nftables`:

```text
table inet nat {
    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        # Do not masquerade traffic destined for remote site or leaving via wg0
        oifname "wg0" return
        ip daddr 10.20.0.0/16 return
        oifname "eth0" masquerade
    }
}
```

3. **Clamp TCP MSS** to prevent PMTU blackholes on paths with restricted ICMP (covered in detail in [WireGuard and MTU](02e-wireguard-mtu-and-fragmentation.md)):

```text
table inet filter {
    chain forward {
        type filter hook forward priority filter; policy drop;
        oifname "wg0" tcp flags syn tcp option maxseg size set rt mtu
        iifname "wg0" tcp flags syn tcp option maxseg size set rt mtu
        ct state established,related accept
        iifname "eth1" oifname "wg0" accept
        iifname "wg0" oifname "eth1" accept
    }
}
```

## Failure Modes on Site Tunnels

- **Stale DNS Endpoint**: WireGuard resolves `Endpoint` hostnames only once at interface startup. If a peer uses Dynamic DNS and its IP changes, the tunnel stays dead until `wg set` refreshes the endpoint (use a lightweight systemd timer or `reresolve-dns` script).
- **Double-NAT Keepalive Starvation**: If both gateways sit behind stateful NAT/firewalls without port forwarding, neither can initiate; at least one side must have a reachable `ListenPort` or use a relay/coordination server.
- **Asymmetric Routing with `rp_filter = 1`**: Dual-tunnel sites running ECMP or active/backup BGP can receive packets on `wg-hub2` while their default route points to `wg-hub1`. Set `net.ipv4.conf.<iface>.rp_filter = 2` (loose mode) on tunnel interfaces so legitimate asymmetric traffic is not silently dropped.
- **Duplicate `AllowedIPs` on One Interface**: Assigning `10.20.0.0/16` to two peers on the same `wg0` interface causes WireGuard to silently remove the prefix from the first peer. Use one interface per peer when multiple tunnels can carry the same destination prefixes.
