# Lesson 04 — Ethernet, ARP, TCP and UDP

## Why this matters on the exam

Packet delivery on every Ethernet LAN depends on Ethernet framing and ARP, while application reachability and ACLs depend on TCP, UDP, and well-known port numbers.

## The Ethernet frame

An IEEE 802.3 Ethernet frame carries:
- **Preamble (7 bytes) + SFD (1 byte):** Clock synchronization and start-of-frame marker.
- **Destination MAC (6 bytes) & Source MAC (6 bytes):** Hardware addresses for this hop.
- **EtherType (2 bytes):** Identifies the L3 payload (`0x0800` = IPv4, `0x0806` = ARP, `0x86DD` = IPv6, `0x8100` = 802.1Q VLAN tag).
- **Payload (46–1500 bytes):** Encapsulated packet (padded to 46 bytes minimum so total frame is at least 64 bytes).
- **FCS (4 bytes):** CRC-32 checksum; frames failing FCS are silently dropped by the receiving NIC/switch.

## MAC addresses

A MAC address is **48 bits (6 bytes)** written in hexadecimal (Cisco format: `0050.56a1.1b2c`).
- **First 24 bits (OUI):** Organizationally Unique Identifier assigned to the vendor.
- **Last 24 bits:** Vendor-assigned device identifier.
- **Special MACs:** Broadcast is `FFFF.FFFF.FFFF`; IPv4 multicast MACs start with `0100.5E`.

## ARP: from an IP address to a MAC address

Before `PC1` (`10.10.10.10`) can send a frame to `10.10.10.1` (its gateway), it needs the gateway's MAC:
1. **ARP Request (Broadcast `FFFF.FFFF.FFFF`):** *"Who has `10.10.10.1`? Tell `10.10.10.10` (`aaaa.bbbb.cccc`)."*
2. **ARP Reply (Unicast):** `10.10.10.1` replies directly to `aaaa.bbbb.cccc` with its MAC.
3. Both hosts cache the IP-to-MAC mapping in their ARP tables.

### Read an ARP table

On Cisco IOS XE (`show ip arp`):
```text
Protocol  Address          Age (min)  Hardware Addr   Type   Interface
Internet  10.10.10.1              -   000c.2911.aa01  ARPA   GigabitEthernet0/0.10
Internet  10.10.10.10             4   0050.56a1.1b2c  ARPA   GigabitEthernet0/0.10
```
An Age of `-` indicates the router's own local interface IP.

### Use case: the printer that works sometimes

NetCo's warehouse printer (`10.10.10.50`) intermittently drops jobs. Running `show ip arp 10.10.10.50` on `HQ-R1` twice over two minutes shows the **Hardware Addr** flipping between two different OUIs—a classic **duplicate IPv4 address** where a newly plugged-in laptop was statically assigned `.50`.

## TCP: delivery with a guarantee

**TCP (Transmission Control Protocol)** is connection-oriented, reliable, and ordered:

### The three-way handshake

1. **Client → Server (`SYN`, seq = x):** Requests a connection and initial sequence number.
2. **Server → Client (`SYN, ACK`, seq = y, ack = x + 1):** Accepts and synchronizes its own sequence number.
3. **Client → Server (`ACK`, seq = x + 1, ack = y + 1):** Connection is `ESTABLISHED`.

### Acknowledgements and the window

TCP tracks every byte with **Sequence** and **Acknowledgement** numbers. If a segment is lost, the sender retransmits. **Flow control (sliding window)** advertises how many unacknowledged bytes the receiver's buffer can accept before pausing.

## UDP: fast and without promises

**UDP (User Datagram Protocol)** is connectionless with an 8-byte header (vs. TCP's 20-byte minimum). No handshake, no retransmissions, no ordering—ideal for latency-sensitive or lightweight request/reply traffic (DNS queries, DHCP, SNMP, Syslog, NTP, VoIP RTP, QUIC).

## Port numbers

Ports multiplex applications on a host (`0–1023` well-known, `1024–49151` registered, `49152–65535` ephemeral):

| Port | Protocol | Service |
|---|---|---|
| `20 / 21` | TCP | FTP (data / control) |
| `22` | TCP | SSH, SCP, SFTP |
| `23` | TCP | Telnet (plaintext — disable) |
| `25` | TCP | SMTP |
| `53` | UDP / TCP | DNS (queries / zone transfers & large replies) |
| `67 / 68` | UDP | DHCPv4 (server / client) |
| `69` | UDP | TFTP |
| `80 / 443` | TCP | HTTP / HTTPS |
| `123` | UDP | NTP |
| `161 / 162` | UDP | SNMP (polling / traps) |
| `514` | UDP | Syslog |

## Summary

Ethernet and ARP handle local hop delivery, while TCP, UDP, and port numbers connect specific applications across the network.

## Key Takeaways

- ARP Request is a Layer 2 **broadcast**; ARP Reply is a Layer 2 **unicast**.
- A flapping MAC address for one IP in `show ip arp` signals a duplicate IP address.
- Memorize well-known TCP/UDP ports—they appear directly in ACL, NAT, and firewall questions.

## Exercise

### Exercise 04 — Find the device with the duplicate address

1. In Packet Tracer, connect `PC1`, `PC2`, and `Printer1` to `SW1`, and connect `SW1` to `R1 (10.10.10.1/24)`.
2. Assign `Printer1` IP `10.10.10.50/24` and accidentally assign `PC2` the same IP `10.10.10.50/24`.
3. Ping `10.10.10.1` from `Printer1`, then from `PC2`.
4. On `R1`, run `show ip arp` and on `SW1`, run `show mac address-table` to locate which physical switch port owns the rogue MAC address.

## Quiz

### Quiz 04 — Ethernet, ARP, TCP and UDP

1. Which destination MAC address is placed in an ARP Request frame?
   - A. `0000.0000.0000`
   - B. `FFFF.FFFF.FFFF`
   - C. `0100.5E00.0001`
   - D. The default gateway's MAC address
2. What is the second packet in a TCP three-way handshake?
   - A. `SYN`
   - B. `ACK`
   - C. `SYN, ACK`
   - D. `FIN, ACK`
3. Which two protocols rely on UDP by default?
   - A. SSH and HTTPS
   - B. DHCP and SNMP
   - C. Telnet and FTP
   - D. SCP and SMTP
4. What does an Ethernet switch do when an incoming frame fails its FCS check?
   - A. Sends an ICMP Error back to the source
   - B. Requests a TCP retransmission
   - C. Drops the frame silently and increments the CRC error counter
   - D. Floods the frame out all ports

### Quiz 04 — Answer key and explanations

1. **B** — ARP Requests are broadcast to all devices in the local broadcast domain (`FFFF.FFFF.FFFF`).
2. **C** — The handshake order is `SYN` → `SYN, ACK` → `ACK`.
3. **B** — DHCP (UDP 67/68) and SNMP (UDP 161/162) use UDP; SSH, HTTPS, Telnet, FTP, SCP, and SMTP all use TCP.
4. **C** — Ethernet detects corrupted frames via the 4-byte FCS and drops them; reliability is left to upper layers like TCP.
