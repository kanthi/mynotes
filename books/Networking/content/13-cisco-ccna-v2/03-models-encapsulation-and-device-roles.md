# Lesson 03 — Models, Encapsulation and Device Roles

## Why this matters on the exam

Almost every troubleshooting question—and every packet-walk exhibit—tests whether you know which header changes at each hop (Layer 2 MACs) and which header stays constant end to end (Layer 3 IPs, absent NAT).

## Why networks are built in layers

Layering divides a complex problem into independent contracts. You can swap copper Ethernet for fiber or Wi-Fi at Layers 1–2 without rewriting TCP, IP, or your web browser.

## The two models

![OSI 7-layer vs TCP/IP 4-layer models and hop-by-hop encapsulation](../../images/diagram-ccna-osi-encapsulation.svg)

### The OSI model: seven layers

| Layer | Name | PDU | Core Responsibility & Examples |
|---|---|---|---|
| **7** | Application | Data | User/app protocols (HTTP, DNS, SSH, DHCP) |
| **6** | Presentation | Data | Encoding, compression, TLS encryption formatting |
| **5** | Session | Data | Dialog control, session setup/teardown |
| **4** | Transport | Segment / Datagram | Port numbers, reliability, segmentation (TCP, UDP) |
| **3** | Network | Packet | Logical addressing and end-to-end routing (IPv4, IPv6, ICMP) |
| **2** | Data Link | Frame | Local hop delivery, MAC addressing, FCS error detection (Ethernet, 802.11) |
| **1** | Physical | Bits | Electrical voltages, light pulses, RF waves, cables, pinouts |

### The TCP/IP model: four layers

TCP/IP collapses OSI Layers 5–7 into **Application**, keeps **Transport (L4)** and **Internet (L3)**, and merges OSI Layers 1–2 into **Network Access (Link)**.

## Encapsulation: envelopes inside envelopes

When `PC1` sends an HTTP request to a server:
1. **L7–L5:** Application creates HTTP payload (**Data**).
2. **L4:** TCP adds source/destination port header → **Segment**.
3. **L3:** IP adds source/destination IP header → **Packet**.
4. **L2:** Ethernet adds source/destination MAC header and FCS trailer → **Frame**.
5. **L1:** NIC transmits raw **Bits** onto the wire.

The receiving host strips headers in reverse order (**de-encapsulation**).

## What changes on the way and what stays

Across a routed path (`PC1` → `SW1` → `R1` → `R2` → `Server`):
- **Stays constant (without NAT):** Source IP, Destination IP, Source Port, Destination Port.
- **Rewritten at every Layer 3 hop (router):** Source MAC (becomes the router's egress interface MAC), Destination MAC (becomes the next-hop router's or final host's MAC), Frame Check Sequence (FCS), and IP **TTL** (decremented by 1).
- **Unchanged by a Layer 2 switch:** Switches forward frames based on Destination MAC without rewriting MACs, IPs, or TTL.

## Who decides what: the device roles

- **Hub / Repeater (L1):** Copies electrical signals to all ports; single collision domain and single broadcast domain.
- **Layer 2 Switch (L2):** Learns source MACs, forwards frames out the specific egress port; breaks up collision domains (one per port) but forwards broadcasts to all ports in the same VLAN.
- **Router (L3):** Inspects Destination IP, looks up the routing table, rewrites L2 headers, and stops Layer 2 broadcasts.
- **Firewall (L3–L7):** Enforces stateful security policy on flows, zones, and application signatures.
- **Access Point (L2 bridge):** Bridges 802.11 wireless frames onto wired 802.3 Ethernet.

### Layer 3 switch or router?

A **Layer 3 (multilayer) switch** (like the Cisco 3650 in Packet Tracer) routes IP packets in hardware ASICs at wire speed between local VLANs (SVIs), whereas a **router** (2911/4331) provides WAN interfaces, rich NAT/VPN/QoS features, and deeper packet buffers for Internet edges.

## Collision domains and broadcast domains

- **Collision domain:** Segment where two simultaneous transmissions collide. Every switch port in full duplex is its own collision domain; a hub shares one collision domain across all ports.
- **Broadcast domain:** Reach of a Layer 2 broadcast (`FF:FF:FF:FF:FF:FF`). Every router interface and every **VLAN** defines a separate broadcast domain.

### Worked example: count the domains

Suppose `R1` connects `G0/0` to `SW1` (with 3 PCs in VLAN 10 and 2 PCs in VLAN 20) and `G0/1` to a 4-port **hub** with 3 PCs:
- **Broadcast domains:** **3** (VLAN 10 on `SW1`, VLAN 20 on `SW1`, and the `R1 G0/1` hub segment).
- **Collision domains:** **7** (5 switch ports to PCs + 1 switch-to-router link + 1 shared collision domain on the hub).

## Use layers to find a fault

- **Bottom-up (L1 → L7):** Best when a single user is completely offline—check link lights/cables (L1), VLAN/MAC (L2), IP/gateway (L3), TCP port/ACL (L4), DNS/HTTP (L7).
- **Divide-and-conquer (start at L3):** Ping the default gateway. If it replies, L1–L3 on the local LAN work; move up to L4–L7 or remote routing. If it fails, drop down to L1–L2.

### Use case: twenty tickets before lunch

At NetCo HQ, 20 users on Floor 2 report "the ERP web app is down," while Floor 3 works fine. Starting divide-and-conquer at L3: a Floor 2 PC **can** ping `10.10.10.1` (gateway) and `10.10.30.50` (ERP server IP), ruling out L1–L3. Running `nslookup erp.netco.local` times out—pointing immediately to a Layer 7 DNS setting pushed to Floor 2's DHCP scope.

## Summary

Layered models let you isolate faults cleanly and predict exactly which headers change at switches versus routers.

## Key Takeaways

- L2 MAC addresses have **link-local** scope and change at every router hop; L3 IP addresses have **end-to-end** scope (barring NAT).
- Every switch port is a separate collision domain; every VLAN or router interface is a separate broadcast domain.
- Divide-and-conquer from Layer 3 (`ping` gateway → `ping` remote IP → `nslookup`) is the fastest exam and production triage method.

## Exercise

### Exercise 03 — Follow one packet through the layers

1. In Packet Tracer, build `PC1 (10.10.10.10/24)` — `SW1` — `R1 (G0/0 10.10.10.1, G0/1 10.10.30.1)` — `Server1 (10.10.30.50/24)`.
2. Switch Packet Tracer from **Realtime** to **Simulation** mode and filter events to **ICMP** and **ARP**.
3. Send a Simple PDU (ping) from `PC1` to `Server1` and step forward packet by packet.
4. Click the envelope at `PC1`, `SW1`, `R1` (Inbound vs. Outbound PDU Details), and `Server1`. Record how **Source/Dest MAC** change across `R1` while **Source/Dest IP** remain `10.10.10.10` → `10.10.30.50` and TTL drops by 1.

## Quiz

### Quiz 03 — Models and devices

1. Which two fields are rewritten by a router when forwarding an IPv4 packet between two Ethernet LANs (without NAT)?
   - A. Source IP and Destination Port
   - B. Source MAC and Destination MAC
   - C. Destination IP and TCP Sequence Number
   - D. VLAN ID and Source IP
2. What is the Layer 4 Protocol Data Unit (PDU) for TCP?
   - A. Frame
   - B. Packet
   - C. Segment
   - D. Bit
3. A 24-port Cisco 2960 switch has 10 PCs in VLAN 10 and 10 PCs in VLAN 20, with no router attached. How many broadcast domains and collision domains are in use on those 20 ports?
   - A. 1 broadcast domain, 20 collision domains
   - B. 2 broadcast domains, 20 collision domains
   - C. 20 broadcast domains, 2 collision domains
   - D. 2 broadcast domains, 2 collision domains
4. A host can ping its default gateway and a remote server by IP address, but fails to open the server by hostname. Which layer is most likely at fault?
   - A. Layer 1 (Physical)
   - B. Layer 2 (Data Link)
   - C. Layer 3 (Network)
   - D. Layer 7 (Application / DNS)

### Quiz 03 — Answer key and explanations

1. **B** — Routers strip the incoming L2 frame, decrement TTL, and build a new L2 frame with the egress interface MAC as source and next-hop MAC as destination.
2. **C** — L4 = Segment (TCP) / Datagram (UDP); L3 = Packet; L2 = Frame; L1 = Bits.
3. **B** — Each VLAN is a separate broadcast domain (2), and each active switch port is its own collision domain (20).
4. **D** — Reachability by IP proves L1–L3 work end to end; failure by hostname isolates name resolution (DNS, Layer 7).
