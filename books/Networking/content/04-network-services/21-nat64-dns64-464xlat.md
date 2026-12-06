---
title: 'NAT64, DNS64 and 464XLAT: Running IPv6-Only Without Losing the IPv4 Internet'
---
# NAT64, DNS64 and 464XLAT: Running IPv6-Only Without Losing the IPv4 Internet

Running an IPv6-only access network (mobile carriers, campus Wi-Fi, cloud VPCs, Kubernetes clusters) eliminates dual-stack address management and private IPv4 exhaustion inside your own infrastructure. Because significant parts of the public internet and legacy software remain IPv4-only, an IPv6-only host still needs seamless access to IPv4 destinations. **NAT64**, **DNS64**, and **464XLAT** provide that bridge.

## NAT64: Stateful IPv6-to-IPv4 Translation

**NAT64** (RFC 6146) is a stateful translator sitting at the boundary between an IPv6-only network and the IPv4 internet. It translates IPv6 packets into IPv4 packets (and back), maintaining a per-flow binding table (Source IPv6, Source Port, Protocol $\leftrightarrow$ Translated Public IPv4, Translated Port) just like traditional NAT44.

To address an IPv4 destination from IPv6, NAT64 embeds the 32-bit IPv4 address inside a `/96` IPv6 prefix (RFC 6052). The IANA **Well-Known Prefix (WKP)** is `64:ff9b::/96`, though operators may also use a **Network-Specific Prefix (NSP)** from their own `/48` or `/56` (required when translating RFC 1918 private IPv4 addresses, because RFC 6052 forbids `64:ff9b::/96` for non-global IPv4 targets).

```text
IPv4 address:  198.51.100.1  (0xc6 0x33 0x64 0x01)
WKP + IPv4:    64:ff9b::198.51.100.1  (equivalent to 64:ff9b::c633:6401)
```

NAT64 also translates ICMPv6 errors (`Packet Too Big`, `Time Exceeded`, `Echo Request`) to and from their ICMPv4 equivalents using **SIIT** (Stateless IP/ICMP Translation, RFC 7915) header-mapping rules.

## DNS64: Synthesizing AAAA Records

An IPv6-only host has no IPv4 stack or IPv4 default route, so it only queries for `AAAA` records. When it looks up an IPv4-only hostname (such as `ipv4only.example.org`), **DNS64** (RFC 6147) intercepts the resolution path on the recursive resolver:

1. The DNS64 resolver queries the authoritative server for `AAAA`.
2. If `AAAA` records exist, DNS64 returns them untouched—traffic flows natively over IPv6, bypassing NAT64 completely.
3. If the authoritative server returns `NOERROR` with zero `AAAA` records (`NODATA`), DNS64 queries for `A` records.
4. For each returned IPv4 address (e.g., `198.51.100.1`), DNS64 synthesizes an `AAAA` record (`64:ff9b::198.51.100.1`) and returns it to the client.

```text
[IPv6-only Host] --- AAAA? legacy.org ---> [DNS64 Resolver] --- AAAA? ---> [Auth DNS] (empty)
                                                  |
                                                  +--- A? ---> [Auth DNS] (198.51.100.1)
                 <-- AAAA: 64:ff9b::198.51.100.1 -+
```

### DNS64 and DNSSEC Conflict

Because DNS64 rewrites `NODATA` into a synthesized `AAAA` record, it **cannot** produce a valid `RRSIG` for the synthesized `AAAA`—the authoritative zone's private signing key is not on the recursive resolver. A validating stub resolver on the client will reject synthesized `AAAA` answers as `BOGUS`.

Modern hosts solve this by learning the NAT64 prefix directly via **PREF64** (Router Advertisement option, RFC 8781) or **`ipv4only.arpa`** (RFC 7050). Once the host's stub resolver knows `64:ff9b::/96` is the local NAT64 prefix, it validates the original `A` record with DNSSEC and performs the `64:ff9b::` synthesis **locally**.

## 464XLAT: Solving IPv4 Literals and Legacy Sockets

NAT64 + DNS64 only works when an application resolves a hostname via DNS and opens an `AF_INET6` socket. It fails whenever software:

- Connects to a hardcoded IPv4 literal (e.g., `http://192.0.2.10` or `1.1.1.1`)
- Calls `AF_INET` socket APIs directly (legacy VPNs, older SIP/VoIP clients, Docker daemons, games)
- Embeds raw IPv4 addresses inside application protocols

**464XLAT** (RFC 6877) adds a **CLAT** (Customer-side Translator) on the endpoint or CPE router in front of the ISP's **PLAT** (Provider-side stateful NAT64):

1. **CLAT (stateless 1:1 SIIT):** Presents a virtual IPv4 interface to local apps using `192.0.0.0/29` (RFC 7335, typically `192.0.0.4`). When an app sends an IPv4 packet to `198.51.100.1`, the CLAT statelessly translates it into an IPv6 packet from the host's CLAT `/128` IPv6 address to `64:ff9b::198.51.100.1`.
2. **PLAT (stateful NAT64):** Receives the IPv6 packet, strips `64:ff9b::/96`, performs stateful NAPT44 to a public IPv4 address, and forwards it to `198.51.100.1`.

Android, iOS, macOS, Windows (WWAN), and OpenWrt all ship built-in CLAT implementations. Networks that deploy **DHCPv4 Option 108** (`IPv6-Only Preferred`, RFC 8925) signal capable hosts to skip DHCPv4 entirely and activate CLAT + NAT64 automatically.

> [!NOTE]
> Dual-stack endpoints and modern browsers still prefer native IPv6 whenever `AAAA` records exist. 464XLAT only touches traffic destined for IPv4-only destinations.

## Practical Configuration and Verification

### Stateful NAT64 on Linux with Jool

**Jool** is the standard kernel-space SIIT and NAT64 implementation for Linux (replacing userspace `tayga` for production throughput):

```bash
# Load the kernel module and create a stateful NAT64 instance using 64:ff9b::/96
sudo modprobe jool
sudo jool instance add "default" --netfilter --pool6 64:ff9b::/96

# Add public IPv4 pool addresses for outbound SNAT
sudo jool -i "default" pool4 add 203.0.113.10 --tcp --udp --icmp

# Inspect active NAT64 sessions
sudo jool -i "default" session display --tcp --udp
```

### DNS64 in Unbound and PREF64 in Router Advertisements

Enable DNS64 in `/etc/unbound/unbound.conf.d/dns64.conf`:

```yaml
server:
    module-config: "dns64 validator iterator"
    dns64-prefix: 64:ff9b::/96
    dns64-synthall: no
```

Advertise the NAT64 prefix to hosts in `radvd` (`/etc/radvd.conf`) using RFC 8781 `nat64prefix` (`PREF64`):

```text
interface eth0 {
    AdvSendAdvert on;
    prefix 2001:db8:10::/64 {
        AdvOnLink on;
        AdvAutonomous on;
    };
    nat64prefix 64:ff9b::/96 {
        AdvValidLifetime 1800;
    };
};
```

### Verifying NAT64 and DNS64 from a Client

```bash
# 1. Verify PREF64 or ipv4only.arpa discovery
dig +short ipv4only.arpa AAAA
# Expected: 64:ff9b::192.0.0.170 and 64:ff9b::192.0.0.171

# 2. Verify DNS64 synthesis for an IPv4-only domain
dig +short ipv4.icanhazip.com AAAA

# 3. Test end-to-end reachability through NAT64
curl -6 https://ipv4.icanhazip.com
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **IPv4 literals fail** | Hostnames load, but `ping 1.1.1.1` or hardcoded-IP apps fail | Network provides NAT64 + DNS64 without a CLAT on the host/CPE | Enable CLAT (464XLAT) and advertise `PREF64` (RFC 8781) + DHCPv4 Option 108 |
| **DNSSEC validation fails** | Validating clients get `SERVFAIL` on IPv4-only domains | DNS64 synthesizes unsigned `AAAA` records | Advertise `PREF64` / `ipv4only.arpa` so clients synthesize locally after validating `A` |
| **PMTUD blackhole / stalls** | Small pings work; TLS handshakes or large HTTP transfers hang | IPv6 header is 20 bytes larger than IPv4, pushing 1500B packets to 1520B | Ensure ICMPv6 `Packet Too Big` passes and clamp TCP MSS on the NAT64/CLAT |
| **Private IPv4 unreachable** | Connections to `64:ff9b::10.0.0.1` fail | `64:ff9b::/96` rejects non-global IPv4 per RFC 6052 | Use a Network-Specific Prefix (e.g., `2001:db8:64::/96`) for internal NAT64 |
