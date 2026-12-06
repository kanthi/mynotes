---
title: DHCPv4 Lease and Relay Troubleshooting
---

# DHCPv4 Lease and Relay Troubleshooting

When an endpoint fails to acquire an IPv4 address, the failure can sit at any of four distinct boundaries: Layer 2 access port forwarding, the client-facing relay interface, the unicast path between relay and DHCP server, or pool/reservation logic on the server itself. Isolating the exact hop where the four-way `DORA` (`Discover`, `Offer`, `Request`, `Ack`) handshake stalls turns guesswork into a deterministic three-minute diagnosis.

![DHCPv4 client, Layer 3 relay agent, and central DHCP server packet flow](../../images/diagram-concept-dhcp-relay.svg)

## The Four-Packet DORA Flow Through a Relay

Tracing a relayed lease from start to finish establishes what must appear at each capture point:

| Step | Message | Source -> Destination | Key Fields |
| :--- | :--- | :--- | :--- |
| 1. Discover | `DHCPDISCOVER` | Client `0.0.0.0:68` -> `255.255.255.255:67` | `giaddr = 0.0.0.0`, `chaddr = client MAC` |
| 1b. Relayed | `DHCPDISCOVER` | Relay `giaddr:67` -> Server `172.16.1.10:67` | `giaddr = 10.10.20.1`, `hops = 1`, Option 82 (if enabled) |
| 2. Offer | `DHCPOFFER` | Server `172.16.1.10:67` -> Relay `10.10.20.1:67` | `yiaddr = 10.10.20.105`, `giaddr = 10.10.20.1`, Opt 54 (Server ID) |
| 2b. Forwarded | `DHCPOFFER` | Relay `10.10.20.1:67` -> Client `yiaddr:68` (or `255.255.255.255:68` if broadcast bit set) | Client learns offered IP and options |
| 3. Request | `DHCPREQUEST` | Client `0.0.0.0:68` -> `255.255.255.255:67` | Opt 50 (`Requested IP = 10.10.20.105`), Opt 54 (`Server ID`) |
| 4. Ack | `DHCPACK` | Server -> Relay -> Client | Lease committed; client runs ARP ACD before configuring IP |

## Diagnostic Workflow: Isolate the Broken Hop

Never start by guessing at DHCP server config. Capture simultaneously (or sequentially) at three checkpoints: **Client -> Relay Ingress -> Server**.

### Step 1: Verify the Client Actually Transmits `DHCPDISCOVER`

On a Linux client, trigger a verbose foreground lease attempt without waiting on `NetworkManager` or `systemd-networkd` background retries:

```bash
# Test lease acquisition cleanly on eth0
sudo dhclient -v -1 eth0
# Or inspect systemd-networkd DHCP state
networkctl status eth0
journalctl -u systemd-networkd -n 40 --no-pager
```

If `tcpdump -ni eth0 port 67 or port 68` on the client shows **outgoing `DHCPDISCOVER` only**, proceed to the relay. If no `DHCPDISCOVER` leaves the NIC, check link carrier (`ip link show eth0`), VLAN tagging, or local firewall rules blocking UDP `68 -> 67`.

### Step 2: Inspect the Relay Agent (Both Sides)

On the Layer 3 gateway acting as relay, capture on **both** the client-facing VLAN (`eth1.20`) and the server-facing uplink (`eth0`):

```bash
sudo tcpdump -ni any -vvv 'port 67 or port 68'
```

Check these four conditions on the relay:
1. **Packet arrives on `eth1.20` but never leaves `eth0`**:
   - The relay daemon (`dhcrelay` or switch `ip helper-address`) is not running on `eth1.20`, or the interface lacks an IPv4 address (relays cannot set `giaddr` on unnumbered interfaces without Link Selection).
   - STP `Listening`/`Learning` delay or 802.1X port authentication is still blocking the switch port.
2. **Packet leaves `eth0` with `giaddr = 0.0.0.0`**:
   - A Layer 2 switch is bridging or snooping instead of an L3 relay, or `dhcrelay` failed to bind the client interface IP.
3. **Packet leaves `eth0` with `giaddr = 10.10.20.1`, but no reply returns**:
   - Routing between `172.16.1.10` and `10.10.20.1` is missing or asymmetric, or a firewall drops `UDP 67 -> 67`.
4. **`DHCPOFFER` arrives on `eth0`, but never leaves `eth1.20`**:
   - `dhcrelay` was started without `-i eth0` (Linux `dhcrelay` drops replies on interfaces it is not listening on).
   - A host `nftables` rule on the relay drops inbound `udp dport 67` from the DHCP server.

### Step 3: Inspect the Central DHCP Server

On the Kea DHCPv4 server (`172.16.1.10`), check packet arrival and server logs:

```bash
sudo tcpdump -ni eth0 -vvv 'port 67'
sudo journalctl -u kea-dhcp4-server -n 50 --no-pager
```

Look for these specific Kea log patterns:

| Log Message / Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| `DHCP4_SUBNET_SELECTION_FAILED` | `giaddr` (`10.10.20.1`) does not match any `subnet4` CIDR in `kea-dhcp4.conf` | Add `10.10.20.0/24` or move secondary subnets into `shared-networks` |
| `DHCP4_PACKET_DROP_0007` / `ALLOC_ENGINE_V4_ALLOC_FAIL` | Pool exhausted (all IPs leased or marked `DECLINED`) | Expand pool, shorten `valid-lifetime`, or clear stale `DECLINED` leases |
| `DHCP4_PACKET_NAK_0001` | Client sent `DHCPREQUEST` for an IP belonging to another subnet (roamed without releasing) | Normal behavior; client should immediately restart `DHCPDISCOVER` |
| No packet in `tcpdump` on server | Upstream ACL, VRF route leak missing, or wrong helper IP | Fix route from `giaddr` to server and return route to `giaddr` |

## Subtle Failure Modes in Production

### 1. Client Sends `DHCPDECLINE` Immediately After `DHCPACK`

**Symptom**: Client receives `DHCPACK`, pauses 1–2 seconds, sends `DHCPDECLINE`, and repeats `DORA` in a loop until the entire pool is marked unavailable.
**Cause**: Per RFC 5227 (IPv4 Address Conflict Detection), the client sends ARP probes for the newly assigned `yiaddr` before configuring it. Another host on the LAN (a static IP collision, stale proxy-ARP router, or duplicate MAC/VM clone) answered the ARP probe.
**Diagnosis**: Capture ARP on the client VLAN (`tcpdump -ni eth1.20 arp`) during a `DORA` attempt to identify the MAC address claiming `yiaddr`.

### 2. Broadcast Flag Mismatch on L2 Switches

**Symptom**: `DHCPOFFER` is sent by the relay to the client, yet Windows or PXE clients never receive it while Linux clients work fine.
**Cause**: Windows and PXE firmware often set the DHCP `flags` Broadcast bit (`0x8000`), requiring the relay to send `DHCPOFFER` as an L2 broadcast (`ff:ff:ff:ff:ff:ff`). If the relay unicasts to `yiaddr` anyway, or if storm-control/broadcast-suppression drops L2 broadcasts on the access port, the client ignores the offer.

### 3. DHCP Snooping Blocking Legitimate Relays or Offers

**Symptom**: Clients on one access switch never receive `DHCPOFFER` even though `tcpdump` on the L3 distribution switch shows `DHCPOFFER` going out.
**Cause**: DHCP Snooping is enabled on the access switch, and the uplink port toward the L3 relay/router is not marked `trusted` (`ip dhcp snooping trust`). The access switch drops all server-to-client `DHCPOFFER`/`DHCPACK` frames entering untrusted ports.

### 4. UDP Checksum Offload Artifacts in Virtual Labs

**Symptom**: `tcpdump` reports `bad udp cksum` on relayed packets, and virtualized clients (`dhclient` / `systemd-networkd`) silently drop `DHCPOFFER` packets.
**Cause**: Virtual NICs (`veth`, `virtio-net`) defer UDP checksum calculation to hardware offload; when packets cross bridges or namespaces without hardware checksum completion, raw sockets used by DHCP clients reject the packet.
**Fix**: Disable TX checksum offload on affected virtual interfaces (`sudo ethtool -K eth0 tx off`) or verify `nftables` is not mangling packets without recalculating checksums.
