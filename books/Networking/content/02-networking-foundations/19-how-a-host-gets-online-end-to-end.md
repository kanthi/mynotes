---
title: '19. End-to-End Walkthrough: How a Host Gets Online'
---

# End-to-End Walkthrough: How a Host Gets Online

Putting every foundational protocol together: what actually happens on the wire between plugging in an Ethernet cable (or associating with a Wi-Fi SSID) and rendering `https://example.com` in a browser? Instead of viewing Link, IP, ARP/ND, DNS, TCP, TLS, and HTTP in isolation, this chapter traces the exact state transitions, header mutations, and failure points of a single host coming online.

![End-to-End Sequence: How a Host Gets Online](../../images/diagram-host-online-sequence.svg)

## Learning goals

By the end of this chapter you can:

- Trace the complete sequence from physical link-up through DHCPv4/SLAAC, ARP/ND, DNS, TCP/QUIC, TLS 1.3, and HTTP
- Distinguish which header fields stay constant end-to-end (`Src`/`Dst` IP, TCP ports) vs. which change at every L3 hop (`Src`/`Dst` MAC, TTL/Hop Limit) or NAT gateway
- Compare the IPv4 (`DORA` + ARP) and IPv6 (`RS`/`RA` SLAAC + DAD + Neighbor Solicitation) bootstrap paths
- Pinpoint which phase failed using `ip`, `resolvectl`, `ss`, and `tcpdump`

## Phase 1: Physical Link, L2 Access, and IP Bootstrap

Before a single IP packet can leave the NIC, Layer 1 and Layer 2 must establish carrier and network access:

1. **Physical Link & L2 Port Admission:**
   - **Wired Ethernet:** Auto-negotiation settles link speed and duplex (e.g., 1000BASE-T full-duplex), and the switch runs Spanning Tree (edge/PortFast skips the 30-second listening/learning delay) and optional 802.1X EAPOL authentication before opening the port.
   - **Wireless (802.11):** The client completes Beacon/Probe discovery, Open/SAE authentication, Association, and the WPA2/WPA3 4-way handshake before the AP unblocks data frames.
2. **IPv4 Bootstrap — DHCP `DORA` (UDP `68 -> 67`):**
   - Having no IP yet, the host sends **DHCP Discover** from `0.0.0.0:68` to `255.255.255.255:67` inside a broadcast Ethernet frame (`FF:FF:FF:FF:FF:FF`).
   - If the DHCP server sits in another subnet, the first-hop router's relay agent (`ip helper-address` / `dhcrelay`) intercepts the broadcast and forwards it as unicast to the central DHCP server (setting `giaddr` so the server picks the right pool).
   - **Offer → Request → Ack:** The server leases `10.0.0.42/24`, default gateway `10.0.0.1`, recursive DNS resolver `10.0.0.53`, and lease timer (`T1`/`T2`). The host performs a quick **ARP Probe** (RFC 5227) to ensure `10.0.0.42` is not already claimed on the LAN.
3. **IPv6 Bootstrap (Parallel Path) — SLAAC & DAD:**
   - The host immediately generates an IPv6 link-local address (`fe80::/64`) and sends an **ICMPv6 Neighbor Solicitation** for its own tentative address (**Duplicate Address Detection — DAD**) to verify uniqueness.
   - It sends a **Router Solicitation (`ff02::2`)**; the router replies with a **Router Advertisement (`ff02::1`)** carrying the `/64` prefix, gateway link-local address, MTU, and `M`/`O` flags indicating whether DHCPv6 supplies addresses or DNS options (RDNSS can also carry DNS directly in the RA).

## Phase 2: Route Lookup and Local Gateway Resolution (ARP / ND)

Suppose the host needs to reach `10.0.0.53` (same subnet) or `93.184.216.34` (remote Internet host):

1. **Longest Prefix Match (`ip route get`):**
   - For `93.184.216.34`, the kernel consults its routing table (`main`), misses the `10.0.0.0/24` connected route, and matches `default via 10.0.0.1 dev eth0`.
   - Notice: the **destination IP** in the packet remains `93.184.216.34`, while the **next-hop IP** for Layer 2 resolution is `10.0.0.1`.
2. **ARP / Neighbor Discovery:**
   - The host checks its neighbor cache (`ip neigh`). If `10.0.0.1` has no entry, it broadcasts an **ARP Request** (`Who has 10.0.0.1? Tell 10.0.0.42`) or, on IPv6, a solicited-node multicast **Neighbor Solicitation**.
   - The router replies with a unicast **ARP Reply** containing its interface MAC (`00:11:22:33:44:55`), which the host caches in `REACHABLE` state.

## Phase 3: DNS Resolution (`UDP/53`, DoT, or DoH)

Before calling `connect()`, the browser invokes `getaddrinfo("example.com")`:

1. **Local Cache & `/etc/hosts`:** The OS checks `/etc/hosts`, mDNS (for `.local`), and the local stub resolver cache (`systemd-resolved` on `127.0.0.53`).
2. **Recursive Query:** On a cache miss, the stub sends `A` and `AAAA` queries (typically over UDP port 53, or DoT TCP/853 / DoH HTTPS/443) to `10.0.0.53`.
3. **Iterative Walk (when the resolver's cache is cold):** The recursive resolver queries a Root nameserver (`.`) → `.com` TLD nameserver → `example.com` authoritative nameserver, validates DNSSEC signatures if configured, and caches the answer up to its TTL.
4. **Happy Eyeballs (RFC 8305):** When both `AAAA` and `A` records return, modern browsers race IPv6 first and start IPv4 after a ~250 ms connection attempt delay, selecting whichever completes the handshake first.

## Phase 4: Transport, NAT, TLS 1.3, and HTTP

Once the browser has `93.184.216.34:443`, packets cross multiple Layer 2 segments and Layer 3 routers:

| Field / Layer | Host NIC Outbound | After Home / Edge NAT Router | Across ISP Core Routers | Web Server NIC Inbound |
|---|---|---|---|---|
| **Src MAC** | Host NIC MAC | Edge WAN MAC | Previous hop router MAC | Last-hop router MAC |
| **Dst MAC** | Gateway LAN MAC (`10.0.0.1`) | ISP Next-Hop MAC | Next hop router MAC | Server NIC MAC |
| **Src IP** | `10.0.0.42` (RFC 1918) | Public WAN IP (SNAT) | Public WAN IP | Public WAN IP |
| **Dst IP** | `93.184.216.34` | `93.184.216.34` | `93.184.216.34` | `93.184.216.34` |
| **Src Port** | Ephemeral (e.g. `51432`) | Translated port (e.g. `40918`) | `40918` | `40918` |
| **IP TTL** | `64` | `63` | Decrements by 1 per hop | `64 - hops` |

1. **TCP 3-Way Handshake (`1 RTT`):** Client sends `SYN` (advertising MSS, e.g. `1460`, SACK Permitted, and Window Scale) → Server replies `SYN-ACK` → Client sends `ACK`. (If using HTTP/3 over QUIC, the transport handshake and TLS 1.3 handshake are combined into a single `1 RTT` UDP exchange.)
2. **TLS 1.3 Handshake (`1 RTT`):** Client sends `ClientHello` with **SNI** (`example.com`), **ALPN** (`h2, http/1.1`), and an ECDHE `key_share`. Server responds with `ServerHello`, encrypted X.509 certificate chain, `CertificateVerify`, and `Finished`. Both sides now derive symmetric AEAD keys.
3. **HTTP/2 Request & Response (`1 RTT`):** The browser sends a multiplexed `HEADERS` frame (`GET / HTTP/2`) inside the TLS stream. The server responds with `200 OK` and HTML payload, which triggers subsequent parallel requests for CSS/JS/images over the same single TCP+TLS connection.

> [!NOTE]
> Look at the round-trip budget for a cold load over TCP + TLS 1.3 + HTTP/2: **1 RTT** (TCP) + **1 RTT** (TLS 1.3) + **1 RTT** (HTTP `GET`) = **3 RTT** after DNS completes. HTTP/3 (QUIC) + TLS 1.3 collapses transport and crypto setup into **1 RTT** (or **0 RTT** on resumption).

## Failure Isolation Matrix

| Symptom | Likely Broken Phase | Command to Verify |
|---|---|---|
| `NO-CARRIER` on interface | Phase 1 (cable, SFP, switchport admin down, 802.1X reject) | `ip -br link show` / `ethtool eth0` |
| Link `UP`, no IPv4 or `169.254.x.x` | Phase 1 (DHCP server unreachable, VLAN mismatch, missing relay) | `tcpdump -ni eth0 port 67 or port 68` |
| Has IP, cannot reach gateway | Phase 2 (ARP blocked, DAI drop, wrong subnet mask) | `ip neigh show` / `arping -I eth0 10.0.0.1` |
| Can ping `1.1.1.1`, fails `curl https://example.com` | Phase 3 (DNS resolver down, UDP/53 blocked, DNSSEC SERVFAIL) | `dig @10.0.0.53 example.com` / `resolvectl status` |
| `SYN_SENT` hangs forever | Phase 4 (firewall drop, asymmetric routing, missing return NAT) | `ss -tan state syn-sent` / `mtr -T -P 443 93.184.216.34` |
| TCP connects, TLS hangs after `ClientHello` | Phase 4 (PMTUD black hole dropping large `Certificate` flight) | `curl -vk --max-time 5 https://example.com` |

## Observe Every Phase Live

Run a single capture before renewing DHCP and fetching a page:

```bash
# Watch DHCP, ARP, ICMPv6 ND, DNS, and TCP SYN/FIN in one capture
sudo tcpdump -i eth0 -nn \
  'port 67 or port 68 or arp or icmp6 or port 53 or (tcp[tcpflags] & (tcp-syn|tcp-fin) != 0)'
```

Check local host state at each layer in parallel:

```bash
# 1. Link & assigned IPv4/IPv6 addresses
ip -br addr show dev eth0

# 2. Route lookup for a remote destination (confirms source IP and gateway)
ip route get 93.184.216.34

# 3. Neighbor cache state for the default gateway
ip neigh show dev eth0

# 4. Active resolver configuration and DNS lookup
resolvectl status 2>/dev/null || cat /etc/resolv.conf
dig +short example.com A example.com AAAA

# 5. Live TCP socket state, negotiated MSS, congestion window, and RTT
ss -tin '( dport = :443 )'
```

## Related reading

- [Packets, Frames, Encapsulation](03-packets-frames-encapsulation.md)
- [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md)
- [From a URL to a Web Response](15-from-a-url-to-a-web-response.md)
- [Happy Eyeballs: Racing IPv6 and IPv4](../08-transport-and-applications/07-happy-eyeballs-v2-v3.md)
