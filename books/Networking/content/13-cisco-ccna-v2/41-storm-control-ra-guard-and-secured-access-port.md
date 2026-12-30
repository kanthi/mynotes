# Lesson 41 — Storm Control, RA Guard and the Secured Access Port

## Why this matters on the exam

Modern dual-stack access switches need protection against both Layer 2 traffic floods (**Storm Control**) and IPv6 rogue routers (**IPv6 RA Guard**)—completing the production "secured access port" blueprint tested in CCNA 200-301 v2.0.

## Storm control: a limit for noise

A failing NIC, misbehaving IoT device, or brief switching loop can flood a VLAN with broadcast, multicast, or unknown-unicast frames, pegging CPU on every host. **Storm Control** monitors traffic rates over 1-second intervals and drops excess traffic (or shuts down the port) when a threshold is crossed:

```cisco
HQ-ACC1(config)# interface range f0/1 - 24
HQ-ACC1(config-if-range)# storm-control broadcast level 10.00 5.00
HQ-ACC1(config-if-range)# storm-control multicast level 20.00 10.00
HQ-ACC1(config-if-range)# storm-control action trap
```
- **Rising threshold (`10.00%`):** Starts suppressing broadcast frames once broadcasts exceed 10% of port bandwidth.
- **Falling threshold (`5.00%`):** Resumes normal forwarding once rate drops back below 5%.
- **Action:** Default drops excess frames; `storm-control action trap` sends an SNMP trap; `storm-control action shutdown` puts the port in `err-disabled`.

## Rogue router advertisements

In IPv6, hosts trust **ICMPv6 Router Advertisements (RAs)** to learn prefixes and their default gateway. If a student or attacker runs an RA daemon (or enables Internet Connection Sharing on Windows/macOS) on a LAN port, every IPv6 host on that VLAN installs the attacker's laptop as its default gateway—either blackholing traffic or launching a silent man-in-the-middle attack!

## RA guard

**IPv6 First-Hop Security — RA Guard** blocks unauthorized ICMPv6 Router Advertisements on untrusted access ports while permitting legitimate RAs on router-facing uplinks:

```cisco
HQ-ACC1(config)# ipv6 nd raguard policy HOST-POLICY
HQ-ACC1(config-nd-raguard)# device-role host
HQ-ACC1(config-nd-raguard)# exit
HQ-ACC1(config)# ipv6 nd raguard policy ROUTER-POLICY
HQ-ACC1(config-nd-raguard)# device-role router
HQ-ACC1(config-nd-raguard)# exit

HQ-ACC1(config)# interface range f0/1 - 24
HQ-ACC1(config-if-range)# ipv6 nd raguard attach-policy HOST-POLICY
HQ-ACC1(config)# interface g0/1
HQ-ACC1(config-if)# ipv6 nd raguard attach-policy ROUTER-POLICY
```
Verify with `show ipv6 nd raguard policy` and `show ipv6 snooping counters`.

## The secured access port

Putting Lessons 17, 21, 26, 40, and 41 together gives NetCo's production gold-standard user access port template:

```cisco
interface range GigabitEthernet1/0/1 - 24
 description Secured-User-Desk
 switchport mode access
 switchport access vlan 10
 switchport voice vlan 20
 switchport nonegotiate
 spanning-tree portfast
 spanning-tree bpduguard enable
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
 ip dhcp snooping limit rate 15
 storm-control broadcast level 10.00 5.00
 storm-control action trap
 ipv6 nd raguard attach-policy HOST-POLICY
 no shutdown
```
*(And shut down all unused ports, placing them in an unused "parking" VLAN like VLAN 999!)*

## Which function was it?

| Symptom on Access Port | Likely Security Feature Triggered |
|---|---|
| `err-disabled` (`bpduguard`) | Rogue switch plugged into PortFast port |
| `err-disabled` (`psecure-violation`) | Unauthorized MAC exceeded `maximum` under `shutdown` mode |
| DHCP works for nobody on new switch | Missing `ip dhcp snooping trust` on uplink |
| Static IP host cannot ping gateway | Missing DAI `arp access-list` |
| IPv6 hosts ignore rogue laptop RAs | **IPv6 RA Guard** (`device-role host`) |
| Broadcast spike throttled at 10% | **Storm Control** |

### Use case: the student who became the Internet

In a university lab, a student accidentally enables IPv6 router sharing on their Linux VM. Within seconds, 30 lab workstations pick up the student's `fe80::` as their IPv6 default gateway and lose external IPv6 access. Deploying **IPv6 RA Guard** (`device-role host`) on all student ports and `device-role router` on the gateway uplink prevents any endpoint from hijacking IPv6 routing again.

## Summary

Storm Control caps Layer 2 broadcast/multicast floods and IPv6 RA Guard blocks rogue Router Advertisements—completing a defense-in-depth secured access port.

## Key Takeaways

- **Storm Control** uses rising/falling bandwidth thresholds to throttle broadcast, multicast, or unknown-unicast storms.
- **IPv6 RA Guard** blocks rogue ICMPv6 RAs on host ports (`device-role host`) while trusting legitimate router uplinks (`device-role router`).
- Always shut down unused switch ports and assign them to an isolated blackhole VLAN.

## Exercise

### Exercise 41 — Build one completely secured port

1. In Packet Tracer on `HQ-ACC1`, configure `Fa0/1` with the full secured access port template supported by Packet Tracer (`switchport mode access`, `access vlan 10`, `voice vlan 20`, `portfast`, `bpduguard`, `port-security maximum 2 sticky`, `violation restrict`, `dhcp snooping limit rate 15`) and shut down unused ports `Fa0/20–24` into VLAN `999`.
2. Write out the IOS XE `storm-control` and `ipv6 nd raguard` additions in your lab notes (for CML-Free / real Catalyst 9000 switches) and verify active features with `show running-config interface f0/1` and `show port-security`.

## Quiz

### Quiz 41 — Storm control, RA guard and the secured port

1. What attack does **IPv6 RA Guard** prevent on an access switch?
   - A. MAC flooding
   - B. Rogue endpoints advertising themselves as IPv6 default routers via ICMPv6 Router Advertisements
   - C. TCP SYN floods
   - D. OSPF neighbor hijacking
2. On a switch port configured with `storm-control broadcast level 10.00 5.00`, when does the switch resume normal broadcast forwarding after a storm subsides?
   - A. Immediately at `9.99%`
   - B. Once broadcast traffic drops below the falling threshold of **`5.00%`**
   - C. Only after a manual `shutdown` / `no shutdown`
   - D. At `0.00%` only
3. What is the security best practice for **unused ports** on an enterprise access switch?
   - A. Leave them `no shutdown` in VLAN 1
   - B. Configure them as `switchport mode trunk`
   - C. Administratively `shutdown` them and assign them to an unused isolated VLAN
   - D. Enable `ip routing` on them
4. Which RA Guard `device-role` should be attached to an access port facing an end-user workstation?
   - A. `router`
   - B. `host`
   - C. `trust`
   - D. `active`

### Quiz 41 — Answer key and explanations

1. **B** — RA Guard drops ICMPv6 Router Advertisements arriving on untrusted host ports.
2. **B** — The second number (`5.00`) is the falling threshold (hysteresis) that prevents rapid on/off oscillation.
3. **C** — Shutting down unused ports and parking them in an unused VLAN prevents unauthorized physical walk-up access.
4. **B** — `device-role host` drops all RAs arriving from the port; `device-role router` is reserved for legitimate router uplinks.
