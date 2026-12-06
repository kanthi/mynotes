---
title: 'WireGuard Multi-Tunnel: AllowedIPs, Policy Routing, Kill Switch'
---

# WireGuard Multi-Tunnel: AllowedIPs, Policy Routing, Kill Switch

Running multiple WireGuard tunnels simultaneously on a single host—for example, a corporate split-tunnel (`wg-corp`), a privacy exit (`wg-exit` with `0.0.0.0/0`), and a site-to-site link (`wg-lab`)—creates immediate routing conflicts if managed naively. Installing two `0.0.0.0/0` default routes in the main routing table breaks connectivity, and `wg-quick`'s automatic `fwmark` rule only works out of the box when a single full-tunnel interface owns the default route. Production multi-tunnel setups require **Policy-Based Routing (PBR)**, **explicit `fwmark` separation**, and a **leak-proof nftables kill switch**.

## Why `wg-quick` Collides on Multi-Tunnel Hosts

When `wg-quick` sees `AllowedIPs = 0.0.0.0/0`, it performs three actions automatically:
1. Assigns a routing table number (`Table = 51820` or an auto-allocated table ID).
2. Adds `0.0.0.0/0 dev wg0 table 51820`.
3. Installs two `ip rule` entries so all traffic *not* marked with WireGuard's `FwMark` uses table `51820`, while WireGuard's own encrypted outer UDP packets bypass it via `suppress_prefixlength 0`.

When you bring up a *second* tunnel with `0.0.0.0/0` or overlapping CIDRs, `wg-quick` creates competing `ip rule` priorities (`32764`, `32765`), or fails to distinguish which application/subnet belongs to which tunnel.

> [!TIP]
> For multi-tunnel hosts, set `Table = off` in `[Interface]` on your WireGuard configs (or use `systemd-networkd` / `ip` commands directly) and manage `ip rule` + routing tables explicitly so tunnel startup order never changes routing behavior.

## Policy-Based Routing (PBR) Across Multiple Tunnels

Suppose a Linux host or gateway has:
- `eth0`: Physical WAN (`192.0.2.10/24`, gateway `192.0.2.1`)
- `wg-corp`: Corporate subnets (`10.100.0.0/16`)
- `wg-exit1`: Full-tunnel exit A (`0.0.0.0/0`) -> Routing Table `101`
- `wg-exit2`: Full-tunnel exit B (`0.0.0.0/0`) -> Routing Table `102`

### Step 1: Assign Distinct `FwMark` Values

Each WireGuard tunnel's encrypted outer UDP packets must bypass the tunnel's own routing table to reach `eth0`. Give each interface a distinct `FwMark` in `[Interface]`:

```ini
# /etc/wireguard/wg-exit1.conf
[Interface]
PrivateKey = <KEY_1>
Address = 10.64.0.2/32
FwMark = 0x101
Table = off

[Peer]
PublicKey = <PEER_1>
Endpoint = 198.51.100.11:51820
AllowedIPs = 0.0.0.0/0
```

```ini
# /etc/wireguard/wg-exit2.conf
[Interface]
PrivateKey = <KEY_2>
Address = 10.65.0.2/32
FwMark = 0x102
Table = off

[Peer]
PublicKey = <PEER_2>
Endpoint = 203.0.113.22:51820
AllowedIPs = 0.0.0.0/0
```

### Step 2: Populate Dedicated Routing Tables and `ip rule`s

Route corporate subnets in the `main` table (`wg-corp`), route LAN/VLAN `192.168.10.0/24` through `wg-exit1` (table `101`), and route `192.168.20.0/24` through `wg-exit2` (table `102`):

```bash
# Corporate split tunnel stays in main table
ip route replace 10.100.0.0/16 dev wg-corp

# Per-tunnel routing tables
ip route replace default dev wg-exit1 table 101
ip route replace default dev wg-exit2 table 102

# Ensure WireGuard outer UDP packets (with FwMark) always use main table (WAN)
ip rule add priority 100 fwmark 0x101 lookup main
ip rule add priority 101 fwmark 0x102 lookup main

# Keep local/corporate traffic in main table before matching exit rules
ip rule add priority 200 to 10.100.0.0/16 lookup main

# Policy rules per source subnet
ip rule add priority 300 from 192.168.10.0/24 lookup 101
ip rule add priority 301 from 192.168.20.0/24 lookup 102
```

Verify packet paths with `ip route get`:

```bash
ip route get 1.1.1.1 from 192.168.10.50
ip route get 1.1.1.1 from 192.168.20.50
ip route get 10.100.5.10 from 192.168.10.50
```

### Alternative: `cgroup` or `uid` Routing for Local Applications

On a workstation or server where specific processes (rather than source subnets) must use `wg-exit2`, tag sockets with `nftables` `meta skuid` or `socket cgroupv2` and match `fwmark` in `ip rule`:

```bash
# Route all traffic from UID 1001 (e.g., backup service) via table 102
ip rule add priority 310 uidrange 1001-1001 lookup 102
```

## Leak-Proof Kill Switch with `nftables`

A routing rule alone is **not** a kill switch. If `wg-exit1` is brought down (`ip link del wg-exit1`), `table 101` becomes empty, and `ip rule` **falls through** to the `main` table—silently leaking unencrypted traffic out `eth0`!

A true kill switch enforces two invariants in `nftables`:
1. **Only** packets carrying WireGuard's `FwMark` (`0x101` / `0x102`)—plus essential LAN/DHCP—are allowed out the physical WAN interface `eth0`.
2. Any non-marked traffic attempting to egress `eth0` is dropped (or rejected with `icmp-admin-prohibited` so applications fail fast instead of hanging).

```text
table inet killswitch {
    chain output {
        type filter hook output priority filter; policy drop;

        # Always allow loopback and established connections
        oifname "lo" accept
        ct state established,related accept

        # Allow local LAN discovery / DHCP
        ip daddr { 192.168.0.0/16, 10.0.0.0/8 } accept

        # Allow WireGuard outer encrypted UDP packets (identified by FwMark)
        meta mark { 0x101, 0x102 } oifname "eth0" accept

        # Allow traffic entering the tunnel interfaces
        oifname { "wg-corp", "wg-exit1", "wg-exit2" } accept

        # Drop/reject everything else attempting to leak out eth0
        reject with icmpx type admin-prohibited
    }

    chain forward {
        type filter hook forward priority filter; policy drop;
        ct state established,related accept
        iifname "eth1" oifname { "wg-corp", "wg-exit1", "wg-exit2" } accept
    }
}
```

> [!CAUTION]
> **DNS leaks bypass tunnel-only kill switches** if your local stub resolver (`systemd-resolved` on `127.0.0.53`) forwards queries to an ISP DNS server on the local subnet (`192.168.1.1`) or if IPv6 is unconfigured in WireGuard while `eth0` has a global IPv6 address. Always configure tunnel-scoped DNS (`DNS = ...` or `resolvectl dns wg-exit1 ...`) and block non-tunnel IPv6 egress in `nftables` if your VPN only provides IPv4.

## Failure Modes in Multi-Tunnel Setups

- **Rule Fall-Through on Interface Flap**: Using `ip rule ... lookup 101` without a `blackhole` fallback or `nftables` kill switch leaks traffic to `main` whenever `wg-exit1` goes down. Adding `ip route replace blackhole default metric 9999 table 101` or an `nftables` drop rule prevents fall-through.
- **Unmarked Local Replies**: When a host receives an incoming SSH connection on `eth0` while a full tunnel is active, return packets default to the tunnel unless an `ip rule` matches the `eth0` source IP (`ip rule add priority 50 from 192.0.2.10 lookup main`) or `connmark` restores the ingress interface mark.
- **Duplicate `FwMark`**: Sharing the same `FwMark` across two tunnels works if both simply bypass to `main`, but prevents per-tunnel firewall accounting or per-ISP policy routing of the outer UDP stream.
