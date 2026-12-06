---
title: DHCP Relay and NAT
---

# DHCP Relay and NAT

Broadcast-based address assignment and private IPv4 addressing both hit hard boundaries at Layer 3 routers. A DHCPv4 client has no IP address when it boots, so it broadcasts `DHCPDISCOVER` to `255.255.255.255`—a packet routers drop by default. Meanwhile, endpoints assigned RFC 1918 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) or RFC 6598 (`100.64.0.0/10`) addresses cannot reach the public internet unless an edge gateway translates their source addresses and tracks connection state.

Deploying central DHCP infrastructure and scalable Network Address Translation (NAT) requires understanding exactly how relay agents rewrite Layer 3 headers and how stateful translation tables (`conntrack` / `nftables`) behave under load.

## Why DHCP Cannot Cross Routers Natively

When a host boots without a lease, it sends a `DHCPDISCOVER` frame with:
- Source MAC: Client NIC MAC
- Destination MAC: `ff:ff:ff:ff:ff:ff` (L2 broadcast)
- Source IP: `0.0.0.0:68` (UDP bootpc)
- Destination IP: `255.255.255.255:67` (UDP bootps)

Routers terminate broadcast domains; they never forward limited broadcasts (`255.255.255.255`) between interfaces. Running a separate DHCP server on every VLAN does not scale in enterprise or data center networks because IPAM, lease databases, DNS updates, and failover must be centralized.

## DHCPv4 Relay Agent Mechanics (RFC 2131 / RFC 1542)

A DHCP Relay Agent (configured on a router SVI, Linux gateway, or Top-of-Rack switch) listens on UDP port `67` on client-facing subnets and forwards client broadcasts as **unicast** UDP packets to one or more central DHCP servers.

```text
[Client] --(Broadcast 0.0.0.0:68 -> 255.255.255.255:67)--> [Relay Agent]
                                                                |
   Sets giaddr = 10.10.20.1 (ingress SVI IP)                    |
   Increments hops = 1                                          |
   Unicasts to Server: 10.10.20.1:67 -> 172.16.1.10:67 -------->+
                                                                v
                                                        [Kea DHCP Server]
                                                    Matches giaddr to subnet
                                                    10.10.20.0/24 pool
```

### Critical BOOTP/DHCP Header Fields

1. **`giaddr` (Gateway IP Address)**: Initially `0.0.0.0`. The first relay agent sets `giaddr` to the IP address of the interface on which it received the client broadcast. Subsequent relays (if chained) MUST NOT overwrite a non-zero `giaddr`. The DHCP server uses `giaddr` for two purposes:
   - Selecting the correct subnet pool (matching `giaddr` against configured subnets).
   - Knowing where to unicast the `DHCPOFFER` and `DHCPACK` replies (destination `giaddr:67`).
2. **`hops`**: Incremented by `1` at each relay hop. Servers discard packets exceeding a hop limit (typically 4 or 16) to stop relay loops.
3. **`flags` (Broadcast Bit `0x8000`)**: If the client sets the broadcast flag (`0x8000`), it cannot receive unicast IP packets before its stack is configured. The relay agent must forward the server's `DHCPOFFER`/`DHCPACK` back to the client as an L2/L3 broadcast (`255.255.255.255:68`). If `flags == 0x0000`, the relay unicasts directly to `yiaddr:68` using `chaddr` (the client's MAC).

> [!IMPORTANT]
> When multiple IP subnets share a single VLAN (secondary IPs on an SVI), `giaddr` alone only identifies the primary IP. In that case, the relay agent must insert DHCP Option 82 Sub-option 5 (Link Selection, RFC 3527) or the server must group the subnets inside a `shared-network` block.

### Production Linux Relay + Kea DHCPv4 Example

On a Linux router or gateway (`10.10.20.1` facing clients, `172.16.1.1` facing the core), `isc-dhcp-relay` (`dhcrelay`) forwards broadcasts from `eth1` to the central Kea server at `172.16.1.10`:

```bash
# Forward DHCPv4 from client interface eth1 to central server via eth0
sudo dhcrelay -4 -i eth1 -i eth0 172.16.1.10
```

> [!NOTE]
> Always include **both** the client-facing interface (`eth1`) and the server-facing uplink (`eth0`) in `-i` arguments when running `dhcrelay`, or the daemon will drop the unicast `DHCPOFFER` returning from the server on `eth0`.

On the central **Kea DHCPv4** server (`172.16.1.10`), `/etc/kea/kea-dhcp4.conf` defines the remote subnet matching `giaddr`:

```json
{
  "Dhcp4": {
    "interfaces-config": {
      "interfaces": [ "eth0" ]
    },
    "lease-database": {
      "type": "memfile",
      "persist": true,
      "name": "/var/lib/kea/kea-leases4.csv"
    },
    "valid-lifetime": 3600,
    "subnet4": [
      {
        "id": 20,
        "subnet": "10.10.20.0/24",
        "pools": [ { "pool": "10.10.20.100 - 10.10.20.240" } ],
        "option-data": [
          { "name": "routers", "data": "10.10.20.1" },
          { "name": "domain-name-servers", "data": "172.16.1.53" }
        ]
      }
    ]
  }
}
```

## DHCPv6 Relay Mechanics (RFC 8415)

IPv6 has no broadcast; clients send `Solicit` messages to the link-local multicast address `ff02::1:2` on UDP port `547` (source port `546`). A DHCPv6 relay agent does **not** merely forward the original packet with a modified field like IPv4 `giaddr`. Instead, it wraps the entire client packet inside a **`Relay-Forward`** message (message type `12`), setting:
- **`link-address`**: A global or ULA IPv6 address on the client-facing link (used by the server for pool selection).
- **`peer-address`**: The client's link-local source IPv6 address (`fe80::...`).
- **Interface-ID Option (Option 18)**: Identifies the ingress interface when `link-address` is `::` or ambiguous.

The server replies with a **`Relay-Reply`** message (type `13`), which the relay unwraps and sends back to `peer-address` on UDP port `546`.

## NAT Architectures and Linux `nftables`

Network Address Translation rewrites IP addresses (and usually TCP/UDP ports, known as NAPT/PAT) in packet headers as traffic crosses an edge router. Modern Linux gateways use **`nftables`** (`nft`), which replaces legacy `iptables` with a unified atomic ruleset, zero-overhead verdict maps, and cleaner NAT hooks.

### Core NAT Patterns

| Pattern | Direction | Mechanism | Common Production Use |
| :--- | :--- | :--- | :--- |
| **SNAT / Masquerade** | Outbound (LAN -> WAN) | Rewrites source IP (and source port on collision) | Internet egress for RFC 1918 subnets |
| **DNAT / Port Forward** | Inbound (WAN -> LAN) | Rewrites destination IP/port before routing | Exposing internal services behind a single public IP |
| **CG-NAT (RFC 6598)** | ISP Access -> Core | Translates `100.64.0.0/10` to shared public pools | Carrier-grade subscriber sharing; deterministic logging |
| **1:1 Stateless NAT** | Bidirectional | Maps entire IP or prefix (`netmap`) without port translation | High-throughput edge routing, overlapping VPNs |

### Production `nftables` NAT Configuration

The following `/etc/nftables.conf` implements IPv4 forwarding, stateful firewalling, outbound SNAT (using static `snat` for a fixed WAN IP rather than `masquerade`, which avoids per-packet interface IP lookups), and an inbound DNAT rule:

```text
#!/usr/sbin/nft -f
flush ruleset

define WAN_IF = "eth0"
define LAN_IF = "eth1"
define WAN_IP = 203.0.113.10

table inet filter {
    chain forward {
        type filter hook forward priority filter; policy drop;

        ct state established,related accept
        ct state invalid drop

        iifname $LAN_IF oifname $WAN_IF accept
        iifname $WAN_IF oifname $LAN_IF ct status dnat accept
    }
}

table ip nat {
    chain prerouting {
        type nat hook prerouting priority dstnat; policy accept;
        iifname $WAN_IF tcp dport 443 dnat to 10.10.20.50:8443
    }

    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        oifname $WAN_IF ip saddr 10.10.20.0/24 snat to $WAN_IP
    }
}
```

Key `nftables` behaviors to understand:
- **Only the first packet of a flow traverses the `nat` chains**: Once `conntrack` creates the connection entry, all subsequent packets (both forward and reply) are translated automatically in `conntrack` without re-evaluating `nat` rules.
- **`ct status dnat accept`**: Automatically permits forwarded packets that matched a `prerouting` DNAT rule without duplicating port lists in both `nat` and `filter`.
- **IPv4 forwarding**: Enable `net.ipv4.ip_forward = 1` in `/etc/sysctl.d/`, or the kernel drops transit packets before `postrouting` is ever reached.

### Hairpin NAT (NAT Loopback)

If an internal client (`10.10.20.15`) connects to the external public IP (`203.0.113.10:443`) which DNATs to an internal server (`10.10.20.50:8443`) on the same LAN:
1. Without hairpinning, the server receives a packet with source `10.10.20.15` and replies directly at Layer 2 to `10.10.20.15`.
2. The client rejects the SYN-ACK because it expects a reply from `203.0.113.10`, not `10.10.20.50`.
3. **Fix**: Add a `postrouting` SNAT rule for traffic leaving `$LAN_IF` that was DNATed (`iifname $LAN_IF oifname $LAN_IF ct status dnat snat to 10.10.20.1`), forcing return traffic back through the router, or use Split-Horizon DNS so internal clients resolve the internal IP directly.

### Connection Tracking (`conntrack`) Sizing and Tuning

Every stateful NAT flow consumes one entry in the kernel `nf_conntrack` hash table (~300–350 bytes per entry). Under high connection rates or DDoS, exhausting `nf_conntrack_max` causes the kernel to silently drop new flows (`nf_conntrack: table full, dropping packet`).

Inspect and size `conntrack` on a production NAT gateway:

```bash
# Inspect current usage and limit
sudo sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
sudo conntrack -S

# Scale to 1M entries (approx 320 MB RAM) and set bucket count = max / 4
sudo sysctl -w net.netfilter.nf_conntrack_max=1048576
echo 262144 | sudo tee /sys/module/nf_conntrack/parameters/hashsize
```

## Failure Modes and Troubleshooting

### DHCP Relay Drops or Wrong Pool Assignment

**Symptom**: Clients time out with `No DHCPOFFERS received`, or receive an IP from the wrong subnet.
**Checks**:
- Capture on the relay's server-facing interface (`tcpdump -ni eth0 port 67`) and verify `giaddr` is non-zero and matches a subnet configured in `kea-dhcp4.conf`.
- Check `hops`: if `hops` increments rapidly to the server's limit, two interfaces or routers are relaying each other's packets in a loop.
- Verify no host firewall drops UDP `67` on the relay's server-facing interface (replies return to `giaddr:67`, not an ephemeral port).

### NAT Port Exhaustion (CG-NAT / High-Density Egress)

**Symptom**: Outbound connections fail randomly with timeouts while CPU and bandwidth look normal.
**Cause**: A single public IP provides at most ~64,512 ephemeral ports per destination `(protocol, dst_ip, dst_port)` tuple—or fewer if the NAT engine restricts port reuse across destinations.
**Fix**: Add a pool of public IPs to `snat to 203.0.113.10-203.0.113.15 persistent`, lower `nf_conntrack_tcp_timeout_time_wait` if safe, or migrate egress to IPv6 / NAT64.

### Asymmetric Routing Breaking Stateful NAT

**Symptom**: Established connections stall immediately after a routing change or multi-WAN failover.
**Cause**: Outbound packets leave via Gateway A (getting SNATed), while inbound return packets arrive via Gateway B, which has no `conntrack` state for the flow and drops them.
**Fix**: Ensure symmetric routing (policy-based routing / `fwmark` pinning per WAN uplink) or synchronize `conntrack` state between HA gateways.
