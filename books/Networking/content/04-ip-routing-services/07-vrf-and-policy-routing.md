---
title: Policy Routing and VRF
---

# Policy Routing and VRF

Standard IP routing evaluates only the packet's destination address against a single global `main` table. Multi-homed gateways, overlapping tenant subnets, and isolated out-of-band management planes require forwarding decisions based on source address, ingress interface, firewall mark, or isolated routing domains. Linux provides two complementary mechanisms: the Routing Policy Database (RPDB) via `ip rule`, and Virtual Routing and Forwarding (VRF) via `l3mdev` master devices.

## Policy-Based Routing with the RPDB (`ip rule`)

The Linux kernel evaluates routing rules in ascending numerical order of priority (`pref`). Each rule matches packet metadata and directs the lookup to a specific routing table ID (`1`–`4294967295`, with named aliases in `/etc/iproute2/rt_tables`):

```bash
ip rule show
# 0:      from all lookup local
# 32766:  from all lookup main
# 32767:  from all lookup default
```

If a lookup in the selected table finds no matching route, evaluation continues to the next rule in priority order. If a route matches (including a default route `0.0.0.0/0` or `blackhole`/`throw`), lookup stops unless `throw` is used to explicitly fall through to the next rule.

### Common RPDB Selectors

| Selector | Example | Use Case |
| :--- | :--- | :--- |
| `from <prefix>` | `ip rule add from 198.51.100.0/24 table 100` | Source-based ISP egress selection |
| `iif <dev>` | `ip rule add iif eth1 table 200` | Ingress-interface-based forwarding |
| `fwmark <mark>` | `ip rule add fwmark 0x10 table 10` | `nftables` / WireGuard / TPROXY steering |
| `uidrange` | `ip rule add uidrange 1000-1000 table 300` | Per-user traffic steering |
| `dsfield` | `ip rule add dsfield 0x2e table 400` | DSCP-based QoS path selection |

### Dual-WAN Symmetric Return with `fwmark` and Conntrack

When a Linux router has two uplinks (`eth0` ISP A, `eth1` ISP B), an inbound connection arriving on `eth1` must leave on `eth1` even if `main` points the default route to `eth0`. Combine `nftables` connection-tracking marks with an `ip rule`:

```text
table inet mangle {
    chain prerouting {
        type filter hook prerouting priority mangle; policy accept;
        iifname "eth1" ct state new ct mark set 0x2
        ct mark 0x2 meta mark set 0x2
    }
    chain output {
        type route hook output priority mangle; policy accept;
        ct mark 0x2 meta mark set 0x2
    }
}
```

Then map `fwmark 0x2` to routing table `200` (which contains ISP B's default gateway):

```bash
ip route add default via 203.0.113.1 dev eth1 table 200
ip rule add fwmark 0x2 table 200 pref 100
```

## Virtual Routing and Forwarding (VRF) in Linux

While `ip rule` steers packets between tables, VRF (`CONFIG_NET_VRF`) creates full Layer 3 routing isolation. A VRF device acts as an `l3mdev` (Layer 3 master device) bound to a dedicated routing table. Interfaces enslaved to that VRF automatically place their connected, local, and dynamic routes into the VRF's table instead of `main`.

### Creating a Management VRF

Isolating out-of-band management (`eth0`) into `vrf-mgmt` prevents management traffic from leaking into the production data-plane `main` table:

```bash
# 1. Create the VRF device bound to table 10
ip link add vrf-mgmt type vrf table 10
ip link set vrf-mgmt up

# 2. Ensure the l3mdev rule exists (kernel usually adds pref 1000 automatically)
ip rule show | grep l3mdev || ip rule add pref 1000 l3mdev lookup

# 3. Enslave the management interface and add the VRF default route
ip link set eth0 master vrf-mgmt
ip route add default via 192.0.2.1 dev eth0 table 10
```

Inspect routes inside the VRF specifically with `ip route show vrf vrf-mgmt` (or `ip route show table 10`).

### Running Daemons and Commands Inside a VRF

A socket opened normally binds to the global namespace, not a VRF. Two mechanisms allow services like `sshd`, `chrony`, or `ping` to operate inside `vrf-mgmt`:

- **Explicit VRF execution (`ip vrf exec`):** Attaches a small eBPF `cgroup/sock_create` hook to a transient cgroup so every socket created by the process automatically sets `SO_BINDTODEVICE` to `vrf-mgmt`:
  ```bash
  ip vrf exec vrf-mgmt ping -c 3 192.0.2.50
  ip vrf exec vrf-mgmt curl -s https://monitoring.example.net/health
  ```
- **Global listener acceptance (`tcp_l3mdev_accept`):** For services listening on `0.0.0.0` (wildcard) that must accept connections arriving on *any* VRF (for example, `sshd` when not running a separate VRF-bound systemd unit):
  ```bash
  sysctl -w net.ipv4.tcp_l3mdev_accept=1
  sysctl -w net.ipv4.udp_l3mdev_accept=1
  ```

> [!IMPORTANT]
> When `net.ipv4.tcp_l3mdev_accept=0` (the Linux default), a socket listening on `0.0.0.0:22` in the default VRF rejects TCP `SYN` packets arriving on an interface enslaved to `vrf-mgmt` unless the daemon is started inside `ip vrf exec vrf-mgmt` or binds directly to `vrf-mgmt` via `SO_BINDTODEVICE`.

## Route Leaking Between VRFs

Because each VRF is its own routing table, traffic cannot cross between VRFs unless explicitly leaked. On Linux routers running FRR, BGP EVPN or `import vrf` leaks specific prefixes between tables while preserving the `dev` nexthop interface. In pure `iproute2`, static route leaking requires specifying both the target interface and next-hop in the source VRF's table (using `nexthop` or `dev` pointing to the peer VRF's attached interface), or using a `veth` pair connecting the two VRFs so traffic traverses a real Layer 3 boundary with independent firewall/conntrack state.

## Production Failure Modes

- **Strict Reverse Path Filtering (`rp_filter=1`) dropping PBR/asymmetric traffic:** Linux's `net.ipv4.conf.<iface>.rp_filter=1` checks whether the source IP of an incoming packet would be routed back out the *same* interface using the default lookup. Under asymmetric PBR or multi-homing, `rp_filter=1` silently drops valid packets (`martian source` if `log_martians=1`). Set `rp_filter=2` (loose mode) or `0` on PBR/VRF interfaces.
- **Missing `local` table priority vs. `l3mdev`:** The `local` rule at `pref 0` matches before `l3mdev` at `pref 1000`. If two VRFs hold overlapping RFC 1918 local IPs (e.g., `10.0.0.1/24` in both `vrf-a` and `vrf-b`), move `local` below `l3mdev` (`ip rule add pref 32765 table local` and delete `pref 0`) so VRF lookups evaluate before local delivery.
- **Default route in `main` catching VRF traffic:** If a VRF table has no route for a destination and the `l3mdev` lookup misses, RPDB evaluation falls through to `pref 32766` (`main`) unless you add a `unreachable` or `throw` fallback at the end of the VRF table (`ip route add unreachable default metric 4278198272 table 10`).
