---
title: 'DHCP Option 82: Relay Agent Information, Circuit IDs and the Renewal Gap'
---

# DHCP Option 82: Relay Agent Information, Circuit IDs and the Renewal Gap

In campus access networks, fiber-to-the-home (FTTH) broadband, and bare-metal data center fabrics, binding IP leases to client MAC addresses breaks down whenever a server NIC is replaced or a subscriber swaps routers. **DHCP Option 82** (Relay Agent Information Option, RFC 3046) solves this by letting the network infrastructure—not the untrusted endpoint—stamp each DHCP packet with the physical switch, port, and VLAN where the request entered.

However, Option 82 introduces a subtle protocol trap during lease renewal (`T1`) that catches even experienced network engineers off guard.

## Anatomy of Option 82 (RFC 3046)

Option 82 is appended to DHCPv4 packets by Layer 2 DHCP Snooping switches or Layer 3 DHCP Relay agents just before the end-of-options marker (`0xff`). It carries nested Type-Length-Value (TLV) sub-options:

| Sub-Option | Name | RFC | Purpose |
| :--- | :--- | :--- | :--- |
| `1` | **Agent Circuit ID** | RFC 3046 | Identifies the local ingress circuit (VLAN + module + port, or ONT/GPON port string) |
| `2` | **Agent Remote ID** | RFC 3046 | Identifies the remote host/switch (switch MAC, chassis serial, or subscriber ID) |
| `5` | **Link Selection** | RFC 3527 | Specifies the subnet IP when `giaddr` belongs to a different/management VRF or primary IP |
| `6` | **Subscriber ID** | RFC 3993 | ASCII subscriber identifier independent of physical port topology |
| `9` | **Vendor-Specific Info** | RFC 4243 | Enterprise-number-scoped metadata (e.g., VRF name in multi-tenant relays) |
| `11` | **Server ID Override** | RFC 5107 | Forces the client to send `T1` renewals through the relay rather than directly to the server |

```text
+--------+--------+-----------------------------------+
| Code=82| Length | Sub-options (TLV)                 |
+--------+--------+-----------------------------------+
                   |
                   +-> [Sub-opt 1: Circuit ID]  "sw-rack4:etp12:vlan100"
                   +-> [Sub-opt 2: Remote ID]   0x001c73a1b2c3
                   +-> [Sub-opt 11: Server ID]  10.10.100.1 (Relay IP)
```

### L2 DHCP Snooping vs. L3 Relay Interaction

When a Layer 2 access switch has DHCP Snooping enabled, it intercepts client broadcasts, inserts Option 82 (`Circuit ID` + `Remote ID`), and leaves `giaddr = 0.0.0.0` (because the L2 switch is not routing). When that frame reaches the upstream Layer 3 distribution router running a DHCP relay:
- **RFC 3046 strict default**: If an L3 relay receives a DHCP packet that **already contains Option 82** while `giaddr == 0.0.0.0`, the relay is supposed to **drop the packet**—assuming a rogue client spoofed Option 82.
- **Production fix**: On the L3 relay, explicitly trust the L2 switch's Option 82 (e.g., `ip dhcp relay information trust-all` or per-port trust), or configure the L2 snooping switch not to insert Option 82 if the L3 leaf switch acts as the direct relay.

> [!CAUTION]
> Never enable Option 82 trust toward untrusted user/server ports without DHCP Snooping active on the access layer. A malicious client can craft a `DHCPDISCOVER` containing another port's Circuit ID to steal its static IP reservation.

## Deterministic Port-Based Addressing in Kea DHCPv4

In bare-metal data centers (for example, provisioning switches or compute racks), reserving an IP by `Circuit ID` guarantees that whatever machine is plugged into `rack04-leaf1` port `Ethernet12` always receives the same IP, even after a motherboard/NIC replacement.

Kea DHCPv4 uses the **`flex_id`** hook library (`libdhcp_flex_id.so`) to extract Option 82 sub-options and treat them as a host reservation identifier:

```json
{
  "Dhcp4": {
    "hooks-libraries": [
      {
        "library": "/usr/lib/x86_64-linux-gnu/kea/hooks/libdhcp_flex_id.so",
        "parameters": {
          "identifier-expression": "relay4[1].hex",
          "replace-client-id": true
        }
      }
    ],
    "host-reservation-identifiers": [ "flex-id", "hw-address" ],
    "subnet4": [
      {
        "id": 100,
        "subnet": "10.10.100.0/24",
        "reservations": [
          {
            "flex-id": "'sw-rack4:etp12:vlan100'",
            "ip-address": "10.10.100.12",
            "hostname": "compute-r4-u12"
          }
        ]
      }
    ]
  }
}
```

## The Renewal Gap (T1 Unicast Bypass)

RFC 2131 defines two timers for every DHCPv4 lease:
- **`T1` (Renewal Timer, default 50% of lease time)**: The client transitions to `RENEWING` and sends a **unicast `DHCPREQUEST`** directly to the DHCP server's IP (the value from Option 54, Server Identifier).
- **`T2` (Rebinding Timer, default 87.5% of lease time)**: If `T1` fails, the client broadcasts `DHCPREQUEST` to `255.255.255.255`, which traverses the relay agent.

**The Renewal Gap**: Because the `T1` `DHCPREQUEST` is a **unicast packet addressed directly to the DHCP server IP** (`172.16.1.10:67`), it is routed normally by the Layer 3 gateway—**completely bypassing the DHCP relay agent process**.

```text
Initial DORA (Broadcast):
  [Client] --(Broadcast)--> [L3 Relay: adds Opt 82]--> [Kea Server]  (Opt 82 PRESENT)

T1 Renewal at 50% Lease (Unicast):
  [Client] --(Unicast dst=172.16.1.10:67)--> [Router forwards normally] --> [Kea Server]
                                              (Relay bypassed: Opt 82 ABSENT!)
```

### Operational Consequences of the Renewal Gap

1. **Broken Port-Based Reservations**: If Kea evaluates `flex-id` (`relay4[1].hex`) on `T1` renewal and finds no Option 82 in the packet, the reservation lookup fails. Depending on configuration, Kea may either `DHCPNAK` the renewal (forcing an outage until `DORA` restarts) or fall back to assigning a random dynamic IP from the pool.
2. **Stale Accounting / RADIUS / Dynamic ACLs**: Systems that log or enforce port bindings on every `DHCPACK` lose visibility of which physical port currently holds the lease during `T1`.
3. **VRF / Link-Selection Ambiguity**: Overlapping RFC 1918 subnets across VRFs cannot rely on Option 82 Sub-option 5 or 9 during `T1` unless the server tracks leases by VRF or forces renewals through the relay.

### Three Production Mitigations

**1. Server ID Override (RFC 5107, Sub-option 11)**

The cleanest protocol fix is **Option 82 Sub-option 11 (Server ID Override)**. When the relay agent inserts Sub-option 11 containing its own client-facing IP (`10.10.100.1`), a compliant DHCP server sets Option 54 (`Server Identifier`) in the `DHCPOFFER`/`DHCPACK` to `10.10.100.1` instead of its real IP (`172.16.1.10`).

At `T1`, the client unicasts `DHCPREQUEST` to `10.10.100.1:67`—which hits the relay agent directly! The relay re-attaches Option 82 (`Circuit ID` + `Remote ID`) and forwards the renewal to the real DHCP server.

**2. `host_cache` / Lease-Based Identity Persistence**

In Kea DHCP, enabling `replace-client-id: true` in `flex_id` stores the synthesized `flex-id` inside the lease database (`client-id` column) during the initial `DORA` exchange. Even if `T1` arrives without Option 82, Kea matches the existing lease by IP/MAC, though any dynamic Option-82-only classification must be guarded with `not member(...)` or `lease4` lookups.

**3. Relay-Side `T1` Interception (Snooping Proxy)**

Some carrier-grade BNGs and campus switches inspect unicast UDP `67` packets traversing the forwarding plane (`T1` renewals), intercept them, inject Option 82, and re-forward them—at the cost of extra control-plane punting on every renewal.

## Inspecting Option 82 on the Wire

Always verify exact byte encoding (`ASCII` vs. binary VLAN/port struct) with `tcpdump` before writing Kea `flex-id` or reservation rules, because switch vendors encode `Circuit ID` differently:

```bash
# Capture DHCP packets on the server and print Option 82 hex/ASCII details
sudo tcpdump -ni eth0 -vvv -s 0 'port 67 or port 68'
```

In `tcpdump -vvv` output, look for `Agent-Information Option 82`:

```text
Agent-Information Option 82, length 26:
  Circuit-ID SubOption 1, length 16: sw-rack4:etp12
  Remote-ID SubOption 2, length 6: 00:1c:73:a1:b2:c3
```

If `Circuit-ID` prints non-ASCII bytes (e.g., `0x00040064000c` for Cisco's default `0004` + 2-byte VLAN + 1-byte module + 1-byte port), match the raw hex string in Kea (`"flex-id": "00040064000c"`) rather than an ASCII string, or configure the switch to format `Circuit ID` as human-readable ASCII.
