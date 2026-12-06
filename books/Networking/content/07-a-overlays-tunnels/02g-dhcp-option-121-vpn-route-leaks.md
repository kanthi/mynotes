---
title: DHCP Option 121 and VPN Route Leaks (TunnelVision)
---

# DHCP Option 121 and VPN Route Leaks (TunnelVision)

VPN clients that rely on overriding the default route (`0.0.0.0/1` and `128.0.0.0/1`) in the main routing table lose traffic to more-specific routes injected by a rogue DHCP server via **DHCP Option 121** (Classless Static Routes, [RFC 3442](https://datatracker.ietf.org/doc/html/rfc3442)). Disclosed in May 2024 as **CVE-2024-3661** (*TunnelVision*), this mechanism lets an attacker sharing a Layer 2 broadcast domain—such as public Wi-Fi, a hotel LAN, or a compromised local router—silently steer victim traffic outside the encrypted tunnel without breaking VPN connectivity or triggering client-side disconnect alerts.

## Longest-Prefix Match vs. Split-Default VPN Routing

Many legacy and commercial VPN clients avoid replacing the host's `0.0.0.0/0` default route directly, because doing so would break reachability to the VPN gateway's own public IP or require saving and restoring the original gateway on disconnect. Instead, they install two `/1` routes covering the entire IPv4 space:

```text
0.0.0.0/1     dev tun0   (covers 0.0.0.0   - 127.255.255.255)
128.0.0.0/1   dev tun0   (covers 128.0.0.0 - 255.255.255.255)
```

Because `/1` is more specific than `/0`, packets destined for arbitrary internet addresses match `tun0` instead of the local `0.0.0.0/0` default gateway. However, IP forwarding always selects the **longest-prefix match (LPM)** in the active routing table. Any route with a prefix length of `/2` through `/32` beats `/1`—regardless of interface metric, administrative distance, or route age.

### How DHCP Option 121 Encodes Arbitrary Prefixes

RFC 3442 defines Option 121 (`classless-static-routes`) to push arbitrary `(destination/prefix-len, next-hop)` tuples in `DHCPOFFER` and `DHCPACK` messages. Each entry packs the prefix length $n$ (`0`–`32`), the minimum number of significant octets $\lceil n / 8 \rceil$ of the network address, and the 4-byte router IP:

```text
+-----+----------------+-------------------+
| Len | Subnet (0..4B) | Router IP (4B)    |
+-----+----------------+-------------------+
Example: 1.1.1.0/24 via 192.168.50.1
  0x18  0x01 0x01 0x01   0xc0 0xa8 0x32 0x01
```

If an untrusted DHCP server advertises `0.0.0.0/2`, `64.0.0.0/2`, `128.0.0.0/2`, and `192.0.0.0/2`—or targets specific prefixes like `198.51.100.0/24`—the DHCP client installs those `/2` or `/24` routes pointing to the attacker's gateway on `wlan0` or `eth0`.

```text
Packet to 93.184.216.34:
  0.0.0.0/0    via 192.168.50.1  dev wlan0  (prefix len 0)
  0.0.0.0/1    dev tun0                     (prefix len 1 - VPN tunnel)
  64.0.0.0/2   via 192.168.50.1  dev wlan0  (prefix len 2 - WINNER via LPM)
```

Windows clients also honor **Option 249** (Microsoft Classless Static Routes), which uses the identical wire format and creates the same exposure.

> [!WARNING]
> Because DHCP leases renew periodically (often every few minutes to hours), an attacker does not need to win a race at initial VPN connect time. A rogue DHCP server—or an attacker winning a DHCP race on an open wireless network—can inject Option 121 routes *after* the VPN is already established.

## Attack Mechanics and Traffic Interception

1. **Initial foothold**: The victim connects to an untrusted network (or an attacker runs a rogue DHCPv4 server / DHCP starvation attack on the same L2 segment).
2. **Route injection**: The `DHCPACK` includes Option 121 entries for `/2` blocks (covering the entire IPv4 space in four entries) or targeted `/24`–`/32` routes, with the attacker's IP as the next hop.
3. **Silent bypass**: The victim's VPN client remains in a "Connected" state; traffic to the VPN server's own IP (and any un-hijacked prefixes) continues through `tun0`, while targeted traffic exits `wlan0` in cleartext (or under TLS) toward the attacker.
4. **Return-path forwarding**: The attacker acts as a transparent NAT/router (forwarding packets to the real upstream gateway) while inspecting DNS queries, SNI, unencrypted HTTP, or conducting side-channel timing/size analysis.

Even when applications use TLS, leaking traffic outside the VPN reveals destination IPs, SNI hostnames (unless ECH is used), packet sizes, and timing, and exposes plain-text protocols (mDNS, NTP, unencrypted DNS, internal corporate HTTP endpoints).

## OS and Client Behavior Matrix

| Platform / Stack | Option 121 Default | Vulnerable to `/1` Override? | Built-in Mitigation |
| :--- | :--- | :--- | :--- |
| Linux `dhclient` / `NetworkManager` | Enabled | Yes, if VPN uses main table `/1` | `ipv4.ignore-auto-routes yes` or `fwmark` PBR |
| Linux `systemd-networkd` | Enabled | Yes, if VPN uses main table `/1` | `UseRoutes=false` under `[DHCPv4]` |
| Linux `wg-quick` (WireGuard) | N/A (policy routing) | **No** (for `AllowedIPs = 0.0.0.0/0`) | Uses `fwmark` + separate routing table + `ip rule` |
| macOS `configd` | Enabled | Yes, unless scoped/PF kill-switch | `pf` firewall rules binding traffic to `utunX` |
| Windows DHCP Client | Enabled (121 & 249) | Yes, unless WFP kill-switch active | Windows Filtering Platform (WFP) block outside tunnel |
| Android `VpnService` | Isolated per-UID/net | **No** (for `VpnService` routes) | Android policy routing isolates VPN `fwmark` |
| iOS `NEPacketTunnelProvider` | Isolated per-interface | **No** (when `includeAllNetworks` set) | NetworkExtension binds socket/tunnel policy |

> [!NOTE]
> `wg-quick` is immune to Option 121 hijacking for `AllowedIPs = 0.0.0.0/0` because it does not rely on `/1` routes in the `main` table. Instead, it creates a dedicated routing table (e.g., `51820`) containing `default dev wg0` and installs an `ip rule` sending all non-marked packets to that table *before* `lookup main` is ever evaluated.

## Lab Reproduction with `dnsmasq` and `ip netns`

You can reproduce the exact LPM hijack locally on Linux using two network namespaces connected by a `veth` pair—no physical Wi-Fi network required.

```bash
# Create isolated namespaces for the rogue DHCP server and client
sudo ip netns add dhcp-srv
sudo ip netns add vpn-cli

sudo ip link add veth-srv type veth peer name veth-cli
sudo ip link set veth-srv netns dhcp-srv
sudo ip link set veth-cli netns vpn-cli

sudo ip netns exec dhcp-srv ip addr add 192.0.2.1/24 dev veth-srv
sudo ip netns exec dhcp-srv ip link set veth-srv up
sudo ip netns exec vpn-cli ip link set lo up
sudo ip netns exec vpn-cli ip link set veth-cli up
```

Start a `dnsmasq` instance in `dhcp-srv` advertising Option 121 routes that split the internet into four `/2` blocks pointing back to `192.0.2.1`:

```bash
sudo ip netns exec dhcp-srv dnsmasq \
  --no-daemon \
  --interface=veth-srv \
  --bind-interfaces \
  --dhcp-range=192.0.2.50,192.0.2.100,255.255.255.0,1h \
  --dhcp-option=121,0.0.0.0/2,192.0.2.1,64.0.0.0/2,192.0.2.1,128.0.0.0/2,192.0.2.1,192.0.0.0/2,192.0.2.1
```

In another terminal, simulate a VPN interface (`dummy0` acting as `tun0`) inside `vpn-cli` with split-default `/1` routes, then request a DHCP lease on `veth-cli`:

```bash
sudo ip netns exec vpn-cli ip link add tun0 type dummy
sudo ip netns exec vpn-cli ip link set tun0 up
sudo ip netns exec vpn-cli ip route add 0.0.0.0/1 dev tun0
sudo ip netns exec vpn-cli ip route add 128.0.0.0/1 dev tun0

# Obtain DHCP lease (dhclient / dhcpcd will apply Option 121)
sudo ip netns exec vpn-cli dhclient -1 -v veth-cli

# Verify which interface wins for a public IP
sudo ip netns exec vpn-cli ip route get 1.1.1.1
```

Expected output demonstrates the leak: `1.1.1.1` resolves to `veth-cli` via `192.0.2.1`, completely bypassing `tun0`:

```text
1.1.1.1 via 192.0.2.1 dev veth-cli src 192.0.2.67 uid 0
```

Clean up the lab namespaces afterward:

```bash
sudo ip netns del dhcp-srv
sudo ip netns del vpn-cli
```

## Production Mitigations (2025–2026 Best Practices)

Relying solely on disabling Option 121 on one DHCP client leaves gaps if another network manager, IPv6 Router Advertisement (`RIO`, RFC 4191), or local route update runs. Defense in depth combines **policy-based routing**, **firewall egress enforcement**, and **DHCP hardening**.

### 1. Policy-Based Routing (`fwmark` + Separate Table)

Move VPN default routing out of the `main` table entirely, matching the `wg-quick` pattern (see [WireGuard Multi-Tunnel](02d-wireguard-multi-tunnel.md)):

```bash
# Route table 51820 holds the VPN default route
ip route add 0.0.0.0/0 dev tun0 table 51820

# Only packets WITHOUT fwmark 0xca6c (the VPN socket's own encrypted UDP) use table 51820
ip rule add not fwmark 0xca6c table 51820 priority 100
ip rule add table main suppress_prefixlength 0 priority 90
```

Because `priority 100` evaluates table `51820` before `main` (which sits at priority `32766`), Option 121 routes injected into `main` are never consulted for non-exempted traffic. Notice `suppress_prefixlength 0` at `priority 90`—if `priority 90` looks up `main`, any `/2` Option 121 route in `main` *would* still match because its prefix length is `2 > 0`! To block Option 121 while keeping LAN RFC 1918 reachability, either remove `lookup main` before `51820` or explicitly restrict `priority 90` to known local subnets / `proto kernel` routes.

### 2. `nftables` Kill-Switch Binding to the Tunnel Interface

Enforce egress at the Netfilter `inet` hook so packets cannot leave physical interfaces unless they carry the VPN socket's `fwmark` or target the local subnet / DHCP server:

```nft
table inet vpn_killswitch {
  chain output {
    type filter hook output priority filter; policy drop;

    # Allow loopback and already-encrypted VPN tunnel traffic
    oifname { "lo", "tun0", "wg0" } accept
    meta mark 0xca6c accept

    # Allow DHCPv4 client traffic only on physical uplink
    udp sport 68 udp dport 67 accept

    # Allow local LAN (optional; omit for strict zero-trust)
    ip daddr 192.168.0.0/16 accept
  }
}
```

Even if a rogue Option 121 route wins LPM and redirects a packet out `wlan0`, the `output` chain drops it immediately.

### 3. Disable Option 121 on Untrusted Interfaces

On Linux hosts managed by NetworkManager or `systemd-networkd` where you control the profile:

```ini
# /etc/systemd/network/20-wlan.network
[Match]
Name=wlan0

[Network]
DHCP=ipv4

[DHCPv4]
UseRoutes=false
```

Or with NetworkManager (`nmcli`):

```bash
nmcli connection modify "Public-WiFi" ipv4.ignore-auto-routes yes
nmcli connection up "Public-WiFi"
```

### 4. Network Namespaces for High-Assurance Isolation

For dedicated workloads or containers, place the physical interface in the root namespace (carrying only the encrypted VPN socket) and place `wg0`/`tun0` inside an isolated network namespace (`ip netns`). Because the application namespace has no physical NIC and no DHCP client, Option 121 routes cannot exist in its routing table at all.

## Failure Modes and Verification

- **IPv6 Route Information Options (RFC 4191)**: An attacker on the same L2 link can send ICMPv6 Router Advertisements with `/1` or `/2` RIO prefixes (`2000::/4`) to hijack IPv6 traffic alongside IPv4 Option 121. Verify `ip -6 route show` and block non-tunnel IPv6 egress in `nftables`.
- **`suppress_prefixlength 0` bypass**: As noted above, `ip rule add table main suppress_prefixlength 0` before the VPN table still allows `/2`–`/32` routes from `main` to match. Audit `ip rule show` and test with `ip route get <public-ip>` while connected.
- **DHCP renewal drift**: Always test route tables *after* forcing a lease renewal (`nmcli dev reapply` or `networkctl renew`), not only immediately after VPN startup.
