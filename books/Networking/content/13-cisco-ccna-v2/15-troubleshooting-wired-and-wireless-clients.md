# Lesson 15 — Troubleshooting Wired and Wireless Clients

## Why this matters on the exam

Real-world tickets start at the endpoint ("my laptop has no Internet"). CCNA tests reading Windows, macOS, and Linux client diagnostics and separating RF/association failures from IP, gateway, and DNS faults.

## Five steps, always in the same order

1. **Link / Association:** Is the Ethernet link up (or Wi-Fi associated to the right SSID with healthy RSSI)?
2. **IP & Mask:** Did the client get a valid subnet IP (not `169.254.x.x` APIPA or `0.0.0.0`)?
3. **Default Gateway:** Can the client `ping` its default gateway?
4. **Remote IP:** Can the client `ping` a known IP beyond the gateway (e.g., `8.8.8.8` or HQ server)?
5. **Name Resolution (DNS):** Can the client resolve hostnames (`nslookup` / `dig`)?

## The commands on three systems

| Task | Windows | macOS | Linux |
|---|---|---|---|
| IP, mask, gateway, DNS | `ipconfig /all` | `ifconfig en0` + `scutil --dns` | `ip addr` + `resolvectl status` |
| Routing table | `route print` | `netstat -rn` | `ip route` |
| ARP cache | `arp -a` | `arp -a` | `ip neigh` |
| DNS test | `nslookup host` | `dig host` | `dig host` |
| Path trace | `tracert host` | `traceroute host` | `traceroute host` |

## Read the output

### Windows
Check `ipconfig /all` for `Autoconfiguration IPv4 Address: 169.254.x.x` (DHCP failed), `Default Gateway` blank or in wrong subnet, and `DNS Servers`.

### macOS
Check `ifconfig en0` for `status: active` and `inet`, and `netstat -rn | grep default` for the default route.

### Linux
Check `ip -br addr` for `UP` and prefix length, and `ip route` for `default via <gateway>`.

## The Wi-Fi link

Inspect RSSI, channel, and link speed (Option-click Wi-Fi icon on macOS, `netsh wlan show interfaces` on Windows, `iw dev wlan0 link` on Linux). RSSI worse than `-75 dBm` or SNR under `20 dB` triggers heavy retries and disconnects.

## Three tests that divide the problem

1. **`ping 127.0.0.1`:** Fails only if the local OS TCP/IP stack is broken.
2. **`ping <default-gateway>`:** Pass proves L1/L2 (cable/Wi-Fi/VLAN/ARP) works; fail isolates the problem to the local LAN/WLAN.
3. **`ping <remote-IP>` vs. `nslookup <name>`:** IP works + name fails = **DNS fault**.

## Wi-Fi: at which stage does it stop?

1. **Association / 802.11 Auth fails:** Weak RSSI, wrong band, or AP overloaded.
2. **802.1X / PSK Auth fails:** Wrong password, expired user certificate, or untrusted RADIUS server CA.
3. **Associated & authenticated, but `169.254.x.x`:** DHCP relay or VLAN mismatch on the AP/WLC port.
4. **Valid IP, no web:** Gateway, ACL, NAT, or DNS fault.

## Security mismatches

A common exam scenario: a laptop configured for **WPA2-Personal** tries to join a **WPA3-Only** SSID (fails immediately), or an 802.1X client rejects the RADIUS server certificate because the enterprise root CA isn't trusted.

### Use case: works at home, fails in the classroom

A student's laptop works on home Wi-Fi (`WPA2-PSK`) and plugs into Ethernet fine, but refuses to connect to NetCo's training room `NetCo-Corp` (`WPA3-Enterprise`). Checking client logs shows `EAP-TLS certificate validation failed`: the laptop's system clock was off by two years, making the valid RADIUS certificate appear expired. Syncing the clock fixes authentication immediately.

## Summary

Following the fixed 5-step sequence (Link → IP → Gateway → Remote IP → DNS) isolates wired and wireless client issues cleanly across Windows, macOS, and Linux.

## Key Takeaways

- Always run the three dividing tests: loopback → gateway → remote IP → DNS.
- `169.254.x.x` after Wi-Fi association means **wireless auth succeeded**, but **DHCP/VLAN failed**.
- Mismatched WPA2/WPA3 settings or invalid system time/CA trust break wireless authentication before IP assignment ever begins.

## Exercise

### Exercise 15 — Four users, four faults

1. In Packet Tracer, connect 4 PCs (`PC1–PC4`) to a switch and router (`10.10.10.1/24`) plus a DNS/Web server (`10.10.30.50`).
2. Inject four distinct faults: `PC1` bad gateway (`10.10.10.99`), `PC2` wrong DNS server (`10.10.30.99`), `PC3` set to DHCP with no DHCP server (gets `169.254.x.x`), and `PC4` plugged into a shut switch port.
3. Diagnose all four using only `ipconfig`, `ping`, `arp -a`, and `nslookup` from each PC's Command Prompt, then repair each fault.

## Quiz

### Quiz 15 — Client troubleshooting

1. A Windows user associates to `NetCo-Corp` Wi-Fi, passes 802.1X authentication, and runs `ipconfig`, seeing `169.254.90.14`. Which stage failed?
   - A. RF signal strength
   - B. 802.1X RADIUS password
   - C. DHCP IP assignment / VLAN reachability
   - D. DNS resolution
2. Which Linux command displays the host's IPv4 routing table?
   - A. `ipconfig /all`
   - B. `ip route`
   - C. `show ip route`
   - D. `arp -d`
3. A user can ping `10.10.10.1` (gateway) and `8.8.8.8`, but cannot open `intranet.netco.local` in a browser. What should you check next?
   - A. Copper cable pinout
   - B. DNS server configuration and reachability (`nslookup`)
   - C. Spanning Tree root bridge
   - D. Duplex mismatch
4. Which command shows the ARP cache on both Windows and macOS?
   - A. `arp -a`
   - B. `show ip arp`
   - C. `route print`
   - D. `tracert`

### Quiz 15 — Answer key and explanations

1. **C** — Passing 802.1X proves L1/L2 wireless auth worked; getting `169.254.x.x` means DHCP Discover never received an Offer.
2. **B** — `ip route` shows Linux routes; `route print` is Windows; `show ip route` is Cisco IOS.
3. **B** — Reaching `8.8.8.8` proves full L1–L3 and NAT connectivity; failure by hostname isolates DNS.
4. **A** — `arp -a` works on both Windows and macOS (and `ip neigh` is preferred on modern Linux).
