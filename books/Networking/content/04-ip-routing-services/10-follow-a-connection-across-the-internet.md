# Follow a Connection Across the Internet

Opening a web application across the Internet exercises DNS resolution, local Layer 2 resolution, ISP edge NAT or IPv6 delegation, inter-domain BGP routing across Internet Exchanges (IXs) and transit providers, and transport-layer state at the destination—often over asymmetric forward and return paths.

![Asymmetric Internet path where Access ISP AS 64496 (198.51.100.0/24) sends the forward request directly across an Internet Exchange to Map Network AS 64498 (203.0.113.0/24), while the reply returns via Transit AS 64497](../../images/diagram-map-request-return-path.svg)

In this trace, a client inside **Access ISP (`AS 64496`, `198.51.100.0/24`)** connects to an API endpoint in **Map Network (`AS 64498`, `203.0.113.0/24`)**.

## Step 1: DNS Resolution and Happy Eyeballs

Before sending a TCP `SYN` or QUIC `Initial` packet, the client resolves the target hostname:

1. **Local cache and recursive resolver:** The browser checks its local cache and `/etc/hosts`, then sends an encrypted DNS query (DoH/DoT or UDP/53 to the ISP resolver). If uncached, the recursive resolver walks the hierarchy (`. -> .example -> ns1.mapnetwork.example`) to fetch `A` (`203.0.113.10`) and `AAAA` records.
2. **Happy Eyeballs v2 (RFC 8305):** On dual-stack clients, the browser races IPv6 and IPv4 connection attempts with a ~250 ms head start for IPv6, using whichever family completes the handshake first.

## Step 2: Local LAN and Access ISP Egress

1. **ARP / Neighbor Discovery:** The client checks its local FIB, sees `203.0.113.10` is off-subnet, and resolves its default gateway's MAC address via ARP (IPv4) or NDP (IPv6).
2. **ISP Access and CGNAT:** The packet reaches the Access ISP's Broadband Network Gateway (BNG) or CMTS. If the ISP uses Carrier-Grade NAT (CGNAT), the BNG translates the client's RFC 6598 address (`100.64.0.0/10`) to a public source IP in `198.51.100.0/24` and records a conntrack entry for the 5-tuple.
3. **IGP inside AS 64496:** The BNG forwards the packet across the ISP's internal OSPF/IS-IS + MPLS/SRv6 backbone toward the border router advertising the best BGP path to `203.0.113.0/24`.

## Step 3: BGP Route Selection and Direct IX Peering

At the border of `AS 64496`, the router holds two BGP routes for `203.0.113.0/24`:

| Path | Next Hop | `AS_PATH` | `Local-Pref` | Selection |
| :--- | :--- | :--- | :--- | :--- |
| Internet Exchange (IX) | IX peer `AS 64498` | `64498` | `200` (settlement-free peer) | **Best path** |
| Upstream Transit | `AS 64497` | `64497 64498` | `100` (paid transit) | Backup |

Because `AS 64496` assigns a higher `Local-Pref` (`200`) to direct IX peering routes—avoiding per-Mbps transit charges and reducing latency—the border router forwards the **1. Request** directly across the IX switching fabric to `AS 64498`. Before accepting the route, modern border routers validate the origin AS against **RPKI Route Origin Authorizations (ROAs)** to drop hijacked `RPKI Invalid` announcements.

## Step 4: Server Processing and Asymmetric Return via Transit

Inside `AS 64498` (`203.0.113.0/24`), the packet traverses an Anycast/ECMP load balancer (e.g., BGP ECMP with `fib_multipath_hash_policy=1`) to the application server, which terminates TLS 1.3 or QUIC and generates the HTTP response.

When `AS 64498` routes the **2. Reply** back to `198.51.100.0/24`, its border router does **not** use the IX path. Common causes of this asymmetry include:

- **Selective prefix announcement or traffic engineering:** `AS 64498` may advertise `198.51.100.0/24` as preferred via `AS 64497` (for example, to balance outbound IX port utilization or because `AS 64496` only peers at a regional IX while `AS 64498` exits from a different POP).
- **Higher `Local-Pref` or shorter internal IGP distance:** `AS 64498`'s egress POP is closer (hot-potato routing) to its transit handoff with `AS 64497` than to the IX router.

As a result, the reply travels `AS 64498 -> AS 64497 -> AS 64496`. Because TCP and QUIC track state at the endpoints (and CGNAT inside `AS 64496` sees both directions because both paths enter/exit `AS 64496`), the connection completes normally.

## Step 5: Observing and Debugging Internet Paths

When latency spikes or packets drop between two ASes, standard `traceroute` only shows the **forward** path (`AS 64496 -> IX -> AS 64498`), hiding issues on the return path (`AS 64498 -> AS 64497 -> AS 64496`).

```bash
# Forward path probing with TCP SYN to port 443 (bypasses UDP/ICMP blocks)
mtr -n -T -P 443 --report --report-cycles 10 203.0.113.10

# Inspect BGP looking-glass or RPKI validity from the origin AS perspective
# (using public Looking Glass / RIPEstat / BGPalerter)
```

> [!NOTE]
> A `traceroute` from client to server only reveals the forward hop sequence. To diagnose return-path congestion or drops, you must run `mtr` or `traceroute` from the **destination** network back toward the client IP, or query a public Looking Glass inside `AS 64498` and `AS 64497`.

## Production Failure Modes

- **Stateful firewall on an asymmetric path:** If a stateful firewall is placed on the IX link in `AS 64496` (seeing the `SYN`) while the `SYN-ACK` returns via `AS 64497` through a different border router, the firewall drops the `ACK` for the third leg of the handshake as out-of-state.
- **RPKI Invalid drop:** If `AS 64498` splits `203.0.113.0/24` into `203.0.113.0/25` without updating its ROA `maxLength`, RPKI-validating peers (`AS 64496` or `AS 64497`) drop the `/25` advertisement, causing a partial or total reachability black hole.
- **IX MTU mismatch or black hole:** Direct IX links sometimes carry jumbo frames (9000 B) internally while transit links enforce 1500 B. If an asymmetric return path hits a 1500 B (or 1420 B tunnel) bottleneck while ICMP *Packet Too Big* is filtered, responses stall silently unless `tcp_mtu_probing=1` or DPLPMTUD is active.
