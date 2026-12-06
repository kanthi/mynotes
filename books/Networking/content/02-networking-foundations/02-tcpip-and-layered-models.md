---
title: TCP/IP and the Layered Stack
---

# TCP/IP and the Layered Stack

Networking stacks divide communication into independent **layers** so hardware, routing protocols, transport congestion control, and applications can evolve without rewriting one another. Changing from copper Ethernet to Wi-Fi 7 or optical DWDM alters only the bottom layer; HTTP, SSH, and gRPC continue operating unchanged above IP.

## The Hourglass Architecture

The Internet protocol suite forms an **hourglass** with **IP (IPv4 and IPv6)** at the narrow waist:

```text
  HTTP/3   gRPC   SSH   DNS   BGP      ◄── Many applications
    │       │      │     │     │
    └───────┴──┬───┴─────┴─────┘
          TCP / UDP / QUIC             ◄── Transport
               │
        [  IPv4 / IPv6  ]              ◄── Narrow waist (universal forwarding)
               │
    ┌──────────┼──────────┐
  Ethernet   Wi-Fi     5G / PPP        ◄── Many link technologies
```

Any link technology that can carry an IP packet can participate in the global Internet, and any application that speaks TCP or UDP can run over any IP network.

## TCP/IP (RFC 1122) vs. OSI Reference Model

While engineers still use OSI numbers ("Layer 2 switch", "Layer 3 router", "Layer 7 load balancer") as shorthand, real operating systems implement the 4-layer TCP/IP stack:

| TCP/IP Layer | OSI Equivalent | Unit (PDU) | Key Protocols | Where It Runs (Linux) |
| :--- | :--- | :--- | :--- | :--- |
| **Application** | L5–L7 (Session, Presentation, Application) | Message / Stream | HTTP/2, HTTP/3, DNS, TLS, SSH, BGP | Userspace process (`nginx`, `sshd`, `frr`) |
| **Transport** | L4 (Transport) | Segment (TCP) / Datagram (UDP) | TCP, UDP, QUIC (over UDP), SCTP | Kernel (`net/ipv4/tcp*`), or Userspace (QUIC) |
| **Internet** | L3 (Network) | Packet | IPv4, IPv6, ICMP, ICMPv6, IPsec | Kernel (`net/ipv4/ip*`, `net/ipv6/`) |
| **Link** | L1–L2 (Physical, Data Link) | Frame / Bits | Ethernet (802.3), 802.1Q, ARP, Wi-Fi | NIC driver, PHY, Kernel `net/core/` |

> [!NOTE]
> OSI Layers 5 (Session) and 6 (Presentation) do not exist as separate protocols in the TCP/IP stack. Session resumption, serialization (Protobuf/JSON), and encryption (TLS 1.3) are implemented inside userspace application libraries.

## Kernel vs. Userspace Execution Path

Understanding where each layer executes clarifies both performance tuning and packet capture behavior:

1. **RX Ring & Driver (L1/L2)**: The NIC writes an incoming frame into a DMA ring buffer and raises an interrupt (NAPI poll). **XDP (eXpress Data Path)** eBPF programs can inspect, drop, or redirect frames here before the kernel allocates an `sk_buff`.
2. **Kernel Network Stack (L2 → L3 → L4)**: The kernel strips the Ethernet header, validates the IP header, performs a routing lookup (forwarding if not local, or delivering locally), and demultiplexes the TCP/UDP payload to a socket queue.
3. **Userspace Socket (`read()`/`recvmsg()`)**: The application reads clean payload bytes without ever seeing Ethernet or IP headers (unless using raw sockets).

> [!TIP]
> `tcpdump` hooks at `AF_PACKET` near the driver boundary. On outbound packets, `tcpdump` sees frames **before** NIC hardware segmentation/checksum offloading; on inbound packets, it sees frames **after** NIC RX ring arrival but **before** `iptables`/`nftables` drops.

## Inspecting Every Layer on a Live Host

Verify each layer of the stack from bottom to top on a Linux host:

```bash
# L1/L2: Physical link state, MAC address, MTU, and interface counters
ip -s link show dev eth0

# L2 Neighbor Cache: IP-to-MAC bindings (ARP / IPv6 Neighbor Discovery)
ip neigh show

# L3: Routing table and source IP selection for a destination
ip route get 1.1.1.1

# L4/L7: Active listening sockets and owning processes
ss -tulpn
```

## Where Strict Layering Breaks in Production

Real networks violate clean layer boundaries for performance, security, and scalability:

- **ECN (Explicit Congestion Notification)**: Routers set bits in the Layer 3 IP header (`ECN=CE`) to warn Layer 4 TCP/QUIC senders of queue buildup without dropping packets.
- **NAT and Stateful Firewalls**: Rewrite Layer 3 IP addresses and Layer 4 TCP/UDP ports simultaneously, breaking end-to-end address transparency.
- **MSS Clamping**: Layer 3 routers inspect and rewrite Layer 4 TCP `SYN` `MSS` options to prevent PMTUD blackholes across tunnels.
- **QUIC (RFC 9000)**: Encrypts transport sequence numbers, ACKs, and connection IDs inside UDP payloads so intermediate middleboxes cannot ossify or tamper with transport behavior.

## Failure-Mode Analysis

### Troubleshooting the Wrong Layer First

- **Symptom**: An engineer spends an hour debugging TLS certificates or `nginx` config when the host cannot even reach its default gateway.
- **Cause**: Jumping straight to Layer 7 without verifying Layer 1–3 reachability.
- **Fix**: Validate bottom-up for connectivity failures (`ip link` -> `ip neigh` -> `ip route get` -> `nc -zv <ip> <port>` -> `openssl s_client`) so each test eliminates an entire class of faults.

### Middlebox Ossification Dropping Modern Protocols

- **Symptom**: HTTP/3 (QUIC over UDP/443) falls back to TCP/443, or TCP Fast Open / ECN connections stall on a corporate path.
- **Cause**: Legacy firewalls or NAT appliances drop UDP/443, strip unknown TCP options, or zero out ECN bits in the IP header.
- **Fix**: Verify path behavior with `curl --http3 -v` or `tcpdump -ni eth0 'udp port 443'` and confirm firewall policies explicitly allow stateful UDP/443 and modern IP/TCP header flags.

## Follow a backend request across the network

A browser request crosses several independent systems: the client resolves a name through DNS, opens a transport connection, negotiates TLS when used, sends an HTTP request, and interprets the response. Debug one layer at a time: verify the DNS answer, confirm the TCP handshake and route, inspect TLS identity and negotiation, then check HTTP status and application behavior. This model also explains why an application framework cannot repair a missing route or a bad DNS delegation. The [backend fundamentals walkthrough](https://eblog.fly.dev/backendbasics.html) develops TCP, DNS, and HTTP from this end-to-end perspective; the [networking guide for DevOps](https://medium.com/write-a-catalyst/networking-for-devops-the-complete-beginner-to-advanced-guide-for-modern-engineers-2cc5be694140) surveys the same operational layers.

## Related Chapters

- [What Is Networking?](01-what-is-networking.md)
- [Packets, Frames, Encapsulation](03-packets-frames-encapsulation.md)
- [Link Layer and Ethernet](04-link-layer-and-ethernet.md)
- [Transport: TCP and UDP](09-transport-tcp-udp.md)
