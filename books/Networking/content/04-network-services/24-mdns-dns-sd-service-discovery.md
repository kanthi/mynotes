---
title: 'Link-Local Service Discovery: mDNS, DNS-SD and Why the Printer Vanishes Across
  VLANs'
---
# Link-Local Service Discovery: mDNS, DNS-SD and Why the Printer Vanishes Across VLANs

Zero-configuration networking lets laptops, phones, printers, and media streamers discover one another without a central DNS server or manual IP entry. Two complementary protocols power this: **mDNS** (Multicast DNS, RFC 6762) for name resolution in `.local.`, and **DNS-SD** (DNS-Based Service Discovery, RFC 6763) for advertising and browsing services.

## mDNS: Serverless Name Resolution on the Local Link

Standard DNS sends unicast queries to a configured recursive resolver on UDP/53. **mDNS** replaces the central server with link-local multicast on **UDP port 5353**:

- **IPv4 multicast group:** `224.0.0.251`
- **IPv6 multicast group:** `ff02::fb`
- **Reserved domain:** `.local.` (RFC 6762 reserves `.local.` exclusively for mDNS)

Every mDNS-capable host runs a responder (`avahi-daemon` on Linux, `mDNSResponder` on macOS/iOS, built-in mDNS on Windows 10/11). When a printer boots and claims `office-printer.local.`, it sends multicast probes to check for name conflicts, then announces its `A` and `AAAA` records to `224.0.0.251:5353` and `ff02::fb:5353`. Any host on the same Layer 2 broadcast domain caches that announcement and can resolve `office-printer.local.` directly.

> [!WARNING]
> Never use `.local` for an internal Active Directory or private unicast DNS zone. Modern OS stub resolvers route `.local` queries to mDNS first, causing erratic timeouts and split-brain failures. Use `.internal` (ICANN-reserved for internal use), `home.arpa.` (RFC 8375), or a subdomain of a domain you own.

## DNS-SD: Finding Services, Not Just Hostnames

Knowing a hostname helps only if you already know it exists. **DNS-SD** (RFC 6763) layers service discovery on top of standard DNS record types (`PTR`, `SRV`, `TXT`), usually carried over mDNS:

1. **Browse (`PTR`):** A laptop looking for AirPrint/IPP printers sends a `PTR` query for `_ipp._tcp.local.` (or `_services._dns-sd._udp.local.` to list all advertised service types).
2. **Service Instance (`PTR` response):** The printer responds with `HP LaserJet._ipp._tcp.local.`.
3. **Locate (`SRV` + `TXT`):** The laptop queries `SRV` and `TXT` for `HP LaserJet._ipp._tcp.local.`. The `SRV` record gives the target hostname (`office-printer.local.`) and TCP port (`631`). The `TXT` record carries key-value metadata (`rp=ipp/print`, `pdl=application/pdf`, `ty=HP LaserJet`).
4. **Resolve (`A` / `AAAA`):** The laptop resolves `office-printer.local.` to an IP and connects to port `631`.

```text
Client                                      Printer (192.168.10.50)
  |-- PTR _ipp._tcp.local. (to 224.0.0.251) -->|
  |<-- PTR "Office Printer._ipp._tcp.local." --|
  |-- SRV + TXT "Office Printer._ipp._tcp.local." -->|
  |<-- SRV office-printer.local.:631, TXT rp=ipp/print --|
  |-- A / AAAA office-printer.local. --------->|
  |<-- A 192.168.10.50 ------------------------|
  |======== Unicast TCP/631 IPP Print Job ====>|
```

## Why the Printer Vanishes Across VLANs

Segmenting a network into VLANs (for example, `VLAN 10` for trusted laptops and `VLAN 20` for printers, AirPlay TVs, and IoT) creates separate Layer 2 broadcast domains separated by a Layer 3 router.

Both `224.0.0.251` and `ff02::fb` are **link-local multicast** addresses (`224.0.0.0/24` and `ff02::/16`). By RFC specification, **routers never forward link-local multicast packets between interfaces**. When a laptop on `VLAN 10` sends an mDNS `PTR` query for `_ipp._tcp.local.`, the router drops it at the `VLAN 10` SVI. The printer on `VLAN 20` never hears the query, and its mDNS announcements never reach `VLAN 10`.

## Bridging Discovery Across VLANs

Two production patterns restore discovery across segmented subnets:

### 1. mDNS Reflector / Repeater (Small to Medium Networks)

An **mDNS reflector** (`avahi-daemon` with `enable-reflector=yes`, OPNsense `os-mdns-repeater`, or a switch/controller mDNS gateway) sits on the router with interfaces in both `VLAN 10` and `VLAN 20`. It listens on `224.0.0.251:5353` / `ff02::fb:5353` and re-transmits received mDNS packets onto the other VLANs.

> [!IMPORTANT]
> An mDNS reflector only copies **discovery** (`udp/5353`). Your Layer 3 firewall must still allow the **data-plane unicast traffic** from `VLAN 10` to `VLAN 20` (for example, TCP `631` for IPP printing, TCP `7000` / `7100` for AirPlay, TCP `8008–8009` for Chromecast). Without those firewall rules, the printer appears in the OS dialog and then times out when you click Print.

In `/etc/avahi/avahi-daemon.conf` on a Linux router:

```ini
[server]
allow-interfaces=eth0.10,eth0.20

[reflector]
enable-reflector=yes
```

On larger Wi-Fi networks, unfiltered reflection turns every phone's AirDrop/Spotify chatter into multicast broadcasts across every SSID. Enterprise controllers (and `avahi` filters or `mdns-repeater` ACLs) filter reflected service types to an explicit allowlist such as `_ipp._tcp`, `_ipps._tcp`, and `_googlecast._tcp`.

### 2. Unicast DNS-SD and Discovery Proxy (Enterprise Scale)

RFC 6763 does not require multicast—DNS-SD works over standard **unicast DNS**. An enterprise can publish `PTR`, `SRV`, and `TXT` records for shared printers in a unicast domain (e.g., `print.corp.example.com`) and advertise that browse domain via DHCP/RA, or deploy an **RFC 8766 Discovery Proxy** on each VLAN that translates unicast DNS-SD queries into local mDNS lookups without flooding multicast across the campus.

## Inspecting mDNS and DNS-SD

```bash
# Browse all IPP printers visible on the local link (Linux / Avahi)
avahi-browse -rt _ipp._tcp

# Browse all advertised DNS-SD service types
avahi-browse -a -t

# Resolve a specific .local hostname
avahi-resolve -n office-printer.local

# Capture raw mDNS queries and announcements on the wire
sudo tcpdump -ni eth0 'port 5353' -vv
```

On macOS, use the built-in `dns-sd` CLI:

```bash
dns-sd -B _ipp._tcp local.
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **Printer visible, printing hangs** | Device shows up across VLANs, but jobs time out | mDNS reflector forwards `udp/5353`, but firewall blocks TCP/631 from client VLAN to printer VLAN | Permit established/new unicast traffic from client VLAN to printer IP on required service ports |
| **Intermittent discovery on Wi-Fi** | Printers appear and disappear randomly on wireless laptops | AP multicast-rate throttling, client isolation, or broken IGMP snooping dropping `224.0.0.251` | Enable multicast-to-unicast conversion on the AP or exempt `224.0.0.0/24` from IGMP snooping drops |
| **`.local` resolution conflicts** | Long 5-second delays resolving internal hostnames | Internal unicast DNS zone uses `.local` | Migrate internal DNS to `.internal`, `home.arpa.`, or a registered subdomain |
| **Multicast storm from reflector** | High airtime utilization on Wi-Fi after enabling mDNS reflection | Reflector bridges all mDNS traffic across 10+ VLANs | Restrict `allow-interfaces` and filter reflected services to printers/cast devices only |
