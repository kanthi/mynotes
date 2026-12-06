---
title: 'Duplicate IPv4 Addresses: Address Conflict Detection and IPv4 Link-Local'
---

# Duplicate IPv4 Addresses: Address Conflict Detection and IPv4 Link-Local

An IPv4 address collision on a Layer 2 broadcast domain breaks connectivity unpredictably: whichever host answered the last ARP request receives the next burst of frames, TCP sessions reset mid-stream, and TLS handshakes fail with cryptic timeouts. Because IPv4 itself has no built-in duplicate detection at the IP layer, hosts rely on **Address Conflict Detection (ACD)** defined in **RFC 5227** and, when no DHCP server is available, **IPv4 Link-Local Addressing (`169.254.0.0/16`)** defined in **RFC 3927**.

## How RFC 5227 Address Conflict Detection Works

ACD uses standard ARP frames crafted with specific source and target fields so that probing does not corrupt the ARP caches of other hosts on the link.

### ARP Probes vs. ARP Announcements

| Frame Type | ARP Opcode | Sender MAC | Sender IP (`spa`) | Target MAC (`tha`) | Target IP (`tpa`) | Purpose |
| --- | --- | --- | --- | --- | --- | --- |
| **ARP Probe** | Request (`1`) | Host MAC | `0.0.0.0` | `00:00:00:00:00:00` | Candidate IP | Ask if another host owns Candidate IP without polluting neighbour caches |
| **ARP Announcement** | Request (`1`) | Host MAC | Candidate IP | `00:00:00:00:00:00` | Candidate IP | Claim Candidate IP and update all peers' ARP caches (Gratuitous ARP) |

Setting `spa = 0.0.0.0` in an ARP Probe is critical. Under RFC 826, any host receiving an ARP Request updates its cache with the `(spa, sha)` pair if `spa` is already cached. Using `0.0.0.0` prevents peers from associating the probing host's MAC with the candidate IP before ownership is confirmed.

### Probing Timeline and Conflict Rules

When an interface configures a new IPv4 address (via DHCP, static assignment, or link-local selection):

1. **Initial random delay**: Wait `0` to `PROBE_WAIT` (`1` second) to desynchronize hosts booting simultaneously after a power event.
2. **Send probes**: Transmit `PROBE_NUM` (`3`) ARP Probes spaced randomly between `PROBE_MIN` (`1` second) and `PROBE_MAX` (`2` seconds).
3. **Detect conflict**:
   - Any ARP packet (Request or Reply) received on that interface with `spa == candidate_ip` (from a different MAC) indicates a conflict.
   - Any ARP Probe received with `spa == 0.0.0.0` and `tpa == candidate_ip` from a different MAC indicates another host is simultaneously probing the same IP.
4. **Announce ownership**: If no conflict is observed after `ANNOUNCE_WAIT` (`2` seconds) following the last probe, send `ANNOUNCE_NUM` (`2`) ARP Announcements spaced `ANNOUNCE_INTERVAL` (`2` seconds) apart.

Total worst-case link-up delay for full RFC 5227 probing is roughly 5–7 seconds. Modern network managers (such as `systemd-networkd`, `NetworkManager`, and `dhcpcd`) implement RFC 5227 in userspace because the Linux kernel itself does not automatically run ACD on `ip addr add` unless configured via a daemon.

### Ongoing Defence After Acquisition

ACD does not stop once an address is claimed. If a host later receives an ARP packet with `spa == own_ip` and `sha != own_mac`, it must defend or yield:

- **Defend**: Send a single ARP Announcement (`spa = own_ip`, `tpa = own_ip`) to reassert ownership. If the conflicting host continues using the IP within `DEFEND_INTERVAL` (`10` seconds), the defending host must either drop the address (for link-local or DHCP) or log a critical conflict alert (for static infrastructure).
- **DHCP `DHCPDECLINE`**: When a DHCP client detects via ACD that the offered lease is already in use, it sends a `DHCPDECLINE` message to the DHCP server (RFC 2131) and restarts discovery rather than binding the colliding address.

## IPv4 Link-Local Addressing (`169.254.0.0/16`)

When a host is configured for dynamic addressing and no DHCP server responds, RFC 3927 defines self-assigned link-local addressing from `169.254.0.0/16` (excluding the first `/24`, `169.254.0.0/24`, and the last `/24`, `169.254.255.0/24`, which are reserved).

1. **Deterministic pseudo-random selection**: The host seeds a PRNG from a persistent per-interface identifier (such as its MAC address) so it tends to pick the same `169.254.x.y` address across reboots, reducing churn.
2. **RFC 5227 probing**: The host probes the selected `169.254.x.y` address. If a collision occurs, it picks a new address in the usable range (`169.254.1.0` through `169.254.254.255`) and repeats, rate-limiting after `MAX_CONFLICTS` (`10`) collisions.
3. **Scope**: Link-local packets must never be forwarded by routers (`TTL = 1` is not required by RFC 3927, though routers drop `169.254.0.0/16` by policy). Note that cloud providers also repurpose `169.254.169.254` for Instance Metadata Services (IMDS) and `169.254.169.253` for link-local DNS, routed over the host's default interface or a dedicated virtual NIC.

> [!WARNING]
> Do not confuse RFC 3927 host link-local fallback with cloud metadata endpoints (`169.254.169.254`). If a cloud VM fails DHCP and falls back to `169.254.0.0/16` on its primary interface, a broad `169.254.0.0/16` on-link route can interfere with gateway-routed metadata traffic unless the metadata IP has a more specific `/32` route.

## Inspecting and Testing Conflicts on Linux

Run `arping` in Duplicate Address Detection (`-D`) mode to perform an RFC 5227-style probe from the command line without assigning the IP:

```bash
# Probe whether 10.0.10.50 is already in use on eth0 (exits 1 if a reply is received)
arping -D -I eth0 -c 3 10.0.10.50
```

In `arping -D`, the `iputils` implementation sends ARP Requests with `spa = 0.0.0.0` and `tpa = 10.0.10.50` and exits non-zero if any peer replies.

To inspect active ACD or DHCP conflict behaviour in `systemd-networkd` or `NetworkManager`:

```bash
# Check systemd-networkd logs for ARP conflict / ACD messages
journalctl -u systemd-networkd --since "1 hour ago" | grep -iE 'conflict|acd|duplicate|169\.254'

# Inspect NetworkManager IPv4 ACD configuration (enabled by default in modern builds)
nmcli -f ipv4.dad-timeout connection show <connection-name>
```

Capture ARP probes and announcements directly on the wire to distinguish a probing host from a live collision:

```bash
# Watch ARP requests/replies with link-layer headers
sudo tcpdump -enni eth0 'arp'
```

Typical output for a clean probe followed by an announcement:

```text
08:20:01.102341 52:54:00:12:34:56 > ff:ff:ff:ff:ff:ff, ethertype ARP (0x0806), length 42: Request who-has 10.0.10.50 tell 0.0.0.0, length 28
08:20:02.418902 52:54:00:12:34:56 > ff:ff:ff:ff:ff:ff, ethertype ARP (0x0806), length 42: Request who-has 10.0.10.50 tell 0.0.0.0, length 28
08:20:03.890112 52:54:00:12:34:56 > ff:ff:ff:ff:ff:ff, ethertype ARP (0x0806), length 42: Request who-has 10.0.10.50 tell 0.0.0.0, length 28
08:20:05.891004 52:54:00:12:34:56 > ff:ff:ff:ff:ff:ff, ethertype ARP (0x0806), length 42: Request who-has 10.0.10.50 tell 10.0.10.50, length 28
```

## Production Failure Modes

- **Silent static IP collisions**: Manual `ip addr add 10.0.10.50/24 dev eth0` or static netplan/ifupdown configurations that bypass ACD never send probes. If another host already owns `10.0.10.50`, both hosts answer ARP, causing intermittent packet loss. Always enable `dad-timeout` in NetworkManager or `DuplicateAddressDetection=ipv4` (default in `systemd-networkd` for DHCP, configurable via `IPv4AcceptRA`/ACD settings) and validate with `arping -D` in provisioning scripts.
- **VRRP / Keepalived failover vs. ACD**: Virtual router IPs intentionally move between MACs during failover. If a host runs aggressive ACD defence on a VIP or misinterprets a peer's gratuitous ARP during preemption, it can drop the VIP. Keepalived manages gratuitous ARP directly and should not be paired with an independent userspace ACD daemon on the VIP address.
- **Switch ARP inspection (DAI) dropping `0.0.0.0` probes**: Some legacy enterprise switches with Dynamic ARP Inspection (DAI) configured without `allow-zero` or `dhcp-snooping` drop ARP Probes (`spa = 0.0.0.0`). This causes ACD to falsely conclude the IP is free, defeating conflict detection.

See [ARP, ND, and Local Resolution](07-arp-nd-and-local-resolution.md) for IPv6 Duplicate Address Detection (DAD) with Neighbor Solicitation, and [Linux Neighbour Tables in Production: Timers, Table Limits and ARP Flux](07b-neighbour-tables-timers-limits-arp-flux.md) for multi-interface ARP behaviour.
