---
title: '18. Sockets, Ports, NAT, and Linux conntrack'
---

# Sockets, Ports, NAT, and Linux `conntrack`

IP addresses deliver packets to a **host**; TCP and UDP **ports** deliver segments to a specific **process**. On the open Internet, **NAT (Network Address Translation)** and **stateful connection tracking (`conntrack`)** rewrite IP/port tuples in flight so thousands of private hosts share one public IP.

![5-Tuple Sockets, SNAT, and Linux conntrack State](../../images/diagram-sockets-nat-conntrack.svg)


![Linux Sockets, Ephemeral Ports, SNAT, and nf_conntrack State](../../images/diagram-nat-conntrack-table.svg)

## The 5-Tuple That Uniquely Identifies Every Flow

The kernel demultiplexes incoming packets using a 5-tuple:

```text
(Protocol, SrcIP, SrcPort, DstIP, DstPort)
   e.g. (TCP, 10.0.1.15, 54321, 93.184.216.34, 443)
```

Because `SrcPort` is chosen dynamically from the host's **ephemeral port range** (`net.ipv4.ip_local_port_range`, typically `32768–60999` on Linux), a single client IP can open tens of thousands of simultaneous connections to the same `93.184.216.34:443`.

## Port Ranges & Common Services

| Range | Name | Examples |
|-------|------|----------|
| `0–1023` | Well-Known Ports | `22` SSH, `53` DNS, `80` HTTP, `443` HTTPS, `179` BGP |
| `1024–49151` | Registered Ports | `3306` MySQL, `5432` PostgreSQL, `6379` Redis, `4789` VXLAN |
| `49152–65535` | Dynamic / Ephemeral | Client-side source ports |

## How SNAT, DNAT, and `conntrack` Work Together

1. **SNAT / Masquerade (Outbound):** When `10.0.1.15:54321` sends a `SYN` toward `93.184.216.34:443`, the NAT router rewrites `SrcIP:SrcPort` to `203.0.113.5:41002` and records the mapping in its `conntrack` table (`NEW -> ESTABLISHED`).
2. **Reverse DNAT (Inbound Reply):** When the server replies to `203.0.113.5:41002`, the router matches the `conntrack` entry and rewrites `DstIP:DstPort` back to `10.0.1.15:54321`.
3. **Port Forwarding (Inbound DNAT):** Exposing an internal web server (`10.0.1.50:8080`) on `203.0.113.5:443` creates a pre-routing DNAT rule before the routing decision.

## Inspecting Live Sockets and `conntrack` on Linux

```bash
# List listening TCP/UDP sockets and owning processes
ss -tulnp

# Inspect active NAT/conntrack entries and table saturation
sudo conntrack -L | head -n 20
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max
```

## Runnable Lab: Linux Network Namespace SNAT + `conntrack`

You can observe SNAT and `nf_conntrack` state transitions on any Linux host without extra containers by wiring two network namespaces (`lan` and `wan`) through a router namespace (`rtr`):

```bash
# 1. Create namespaces and veth pairs
sudo ip netns add lan && sudo ip netns add rtr && sudo ip netns add wan
sudo ip link add veth-lan type veth peer name veth-rtr-in
sudo ip link add veth-rtr-out type veth peer name veth-wan
sudo ip link set veth-lan netns lan
sudo ip link set veth-rtr-in netns rtr
sudo ip link set veth-rtr-out netns rtr
sudo ip link set veth-wan netns wan

# 2. Assign IPs and default routes
sudo ip -n lan addr add 10.0.1.15/24 dev veth-lan && sudo ip -n lan link set veth-lan up
sudo ip -n lan route add default via 10.0.1.1
sudo ip -n rtr addr add 10.0.1.1/24 dev veth-rtr-in && sudo ip -n rtr link set veth-rtr-in up
sudo ip -n rtr addr add 203.0.113.5/24 dev veth-rtr-out && sudo ip -n rtr link set veth-rtr-out up
sudo ip -n wan addr add 203.0.113.20/24 dev veth-wan && sudo ip -n wan link set veth-wan up

# 3. Enable forwarding + nftables masquerade inside rtr
sudo ip netns exec rtr sysctl -w net.ipv4.ip_forward=1
sudo ip netns exec rtr nft -f - <<'EOF'
table ip nat {
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    oifname "veth-rtr-out" masquerade
  }
}
EOF

# 4. Generate a TCP flow and inspect conntrack on rtr
sudo ip netns exec wan nc -lk 8080 >/dev/null &
sudo ip netns exec lan nc -zv 203.0.113.20 8080
sudo ip netns exec rtr conntrack -L

# 5. Cleanup
sudo ip netns del lan && sudo ip netns del rtr && sudo ip netns del wan
```

> [!WARNING]
> On busy NAT gateways or Kubernetes nodes, exhausting `nf_conntrack_max` causes the kernel to silently drop new `SYN` packets (`nf_conntrack: table full, dropping packet`). Always monitor `nf_conntrack_count / nf_conntrack_max`.
