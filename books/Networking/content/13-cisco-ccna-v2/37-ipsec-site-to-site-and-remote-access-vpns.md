# Lesson 37 — IPsec Site-to-Site and Remote-Access VPNs

## Why this matters on the exam

CCNA tests comparing **Site-to-Site IPsec VPNs** vs. **Remote-Access VPNs**, IPsec protocols (IKEv2, ESP vs. AH), Transport vs. Tunnel mode, GRE over IPsec, and split tunneling.

## Private over public

A **VPN (Virtual Private Network)** builds an encrypted, authenticated tunnel across an untrusted public Internet—providing **Confidentiality** (AES encryption), **Integrity** (SHA-256 HMAC), **Authentication** (Pre-Shared Key or X.509 certificates), and **Anti-Replay protection**.

## Who does what?

- **IKE (Internet Key Exchange — UDP 500, or UDP 4500 for NAT-T):** Negotiates security policies (**Security Associations / SAs**), authenticates peers, and derives symmetric session keys via Diffie-Hellman.
- **ESP (Encapsulating Security Payload — IP Protocol 50):** Provides **encryption + integrity + authentication** (the production standard).
- **AH (Authentication Header — IP Protocol 51):** Provides integrity/authentication **only (no encryption)** and breaks through NAT—rarely used today.

## IKEv1 and IKEv2

- **IKEv1 (legacy):** Phase 1 (Main Mode 6 messages or Aggressive Mode 3 messages) + Phase 2 (Quick Mode).
- **IKEv2 (modern standard):** Faster (4 messages total), built-in NAT-T and Dead Peer Detection (DPD), lower overhead, better mobility for remote laptops.

## Transport mode and tunnel mode

| Mode | What Gets Encrypted | New Outer IP Header? | Typical Use |
|---|---|---|---|
| **Tunnel Mode** | **Entire original IP packet** (header + payload) | **Yes** (uses VPN gateway public IPs) | **Site-to-Site VPNs** between HQ and Branch routers |
| **Transport Mode** | **Payload only** (original IP header stays intact) | **No** | Host-to-host or **GRE over IPsec** (since GRE already adds an outer header!) |

## Why does NetCo use GRE as well?

Plain IPsec Tunnel Mode only encrypts **unicast** IP packets—it cannot natively carry **OSPF multicast Hellos (`224.0.0.5`)**! Wrapping packets in **GRE (Generic Routing Encapsulation, IP Protocol 47)** first creates a virtual point-to-point tunnel interface (`Tunnel0`) that carries OSPF/multicast cleanly, and then **IPsec encrypts the GRE tunnel** (**GRE over IPsec**).

## Two designs

- **Site-to-Site VPN:** Always-on encrypted tunnel between two fixed gateways (`HQ-R1` ↔ `BR1-R1`). End users need **zero VPN client software**—routing sends branch traffic through the tunnel transparently.
- **Remote-Access VPN:** On-demand tunnel from a traveling employee's laptop/phone (e.g., **Cisco Secure Client / AnyConnect** over **TLS/DTLS TCP/UDP 443** or **IKEv2**) into the HQ VPN concentrator/firewall.

## Split tunneling

On a remote-access VPN:
- **Full tunneling:** Sends **100%** of the laptop's traffic (including YouTube and public web) through HQ for inspection—maximum security, higher HQ bandwidth load.
- **Split tunneling:** Sends **only corporate subnets (`10.10.0.0/16`)** through the encrypted VPN while letting public Internet traffic exit directly via the user's local Wi-Fi—better performance, requires endpoint firewall protection.

## Look at a tunnel

Verify IPsec status on IOS XE with:
- `show crypto ikev2 sa` (or `show crypto isakmp sa` for IKEv1) — confirms `READY` / `QM_IDLE` control tunnel.
- `show crypto ipsec sa` — confirms incrementing `#pkts encaps` and `#pkts decaps` counters! (If `encaps` increments while `decaps` stays `0`, check return routing or ISP firewall blocking UDP 500/4500/ESP 50.)

### Use case: the accountant on the train

NetCo's accountant works from hotel and train Wi-Fi over a Remote-Access TLS VPN (Cisco Secure Client) on TCP 443—which passes cleanly through restrictive hotel captive portals that block IPsec ESP (Protocol 50) and UDP 500.

## Summary

IPsec secures private traffic across public networks using IKEv2 key exchange and ESP encryption—deployed as Tunnel Mode for site-to-site links, GRE over IPsec for dynamic OSPF routing, and TLS/IKEv2 Remote-Access VPNs for mobile users.

## Key Takeaways

- **ESP (IP Protocol 50)** encrypts + authenticates; **AH (IP Protocol 51)** does **not** encrypt.
- **Tunnel Mode** adds a new outer IP header (site-to-site); **Transport Mode** keeps the original IP header (often paired with GRE).
- **GRE over IPsec** enables running OSPF multicast over an encrypted WAN tunnel.

## Exercise

### Exercise 37 — Choose a VPN for each case

1. Match each NetCo need to the right VPN design: (a) Permanent HQ-to-Branch-1 link running OSPF, (b) Traveling sales reps on hotel Wi-Fi, (c) Encrypting traffic between two Linux servers on the same WAN without dynamic routing.
2. In Packet Tracer (on a router with the `securityk9` license enabled via `license boot module c2900 technology-package securityk9`), build a `Tunnel0` GRE link between `HQ-R1` and `BR1-R1` and verify `show interface tunnel 0` is `up/up`.

## Quiz

### Quiz 37 — IPsec VPNs

1. Which IPsec protocol provides **both confidentiality (encryption) and integrity**?
   - A. AH (Protocol 51)
   - B. ESP (Protocol 50)
   - C. GRE (Protocol 47)
   - D. ICMP (Protocol 1)
2. Why do engineers pair **GRE** with **IPsec** on a Site-to-Site WAN link?
   - A. GRE adds stronger encryption than AES-256
   - B. Plain IPsec cannot natively carry multicast dynamic routing protocols like OSPF, whereas GRE can
   - C. GRE eliminates the need for IP addresses
   - D. GRE replaces TCP port 443
3. What is the difference between **Full Tunneling** and **Split Tunneling** on a remote-access VPN?
   - A. Split tunneling sends only corporate traffic through the VPN and sends public Internet traffic directly via the local ISP
   - B. Split tunneling encrypts traffic twice
   - C. Full tunneling only works on Ethernet
   - D. Split tunneling disables authentication
4. Which UDP port does IPsec use for **NAT Traversal (NAT-T)** when a VPN endpoint sits behind a NAT router?
   - A. UDP 53
   - B. UDP 500
   - C. UDP 4500
   - D. TCP 22

### Quiz 37 — Answer key and explanations

1. **B** — ESP (IP Protocol 50) provides encryption, integrity, and authentication; AH does not encrypt.
2. **B** — GRE encapsulates multicast OSPF Hellos into unicast packets, and IPsec encrypts the GRE packets.
3. **A** — Split tunneling keeps corporate traffic inside the VPN while offloading general web traffic to the user's local connection.
4. **C** — IKE starts on UDP 500 and switches to **UDP 4500** (encapsulating ESP in UDP) when NAT is detected.
