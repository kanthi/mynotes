# Lesson 39 — Extended and Named ACLs with Troubleshooting

## Why this matters on the exam

Extended Named ACLs let you permit or deny specific protocols and TCP/UDP ports between exact subnets. CCNA tests syntax order, placement (`in` vs. `out`), sequence-number editing, and reading `show access-lists` hit counters.

## Anatomy of a line

```text
permit tcp 10.10.40.0 0.0.0.255 host 10.10.30.60 eq 554
  |     |         |                  |            |
Action Proto   Source + Wildcard  Destination  Dst Port
```
Common port operators: `eq` (equal), `neq` (not equal), `gt` (greater than), `lt` (less than), `range 8000 8080`.
- Remember: `permit ip` matches **all** IP traffic (TCP, UDP, ICMP); `permit tcp` matches **TCP only** (not ICMP ping or UDP DNS!).

## `IOT-IN`: a rule for the cameras

NetCo's IP cameras (`10.10.40.0/24`) should only stream video (`TCP 554` RTSP) to the NVR (`10.10.30.60`), query internal DNS (`UDP 53` to `10.10.30.10`), and sync NTP (`UDP 123` to `10.10.30.10`), while being blocked from everything else (including User VLAN 10 and the Internet!):

```cisco
HQ-DIST1(config)# ip access-list extended IOT-IN
HQ-DIST1(config-ext-nacl)# 10 permit tcp 10.10.40.0 0.0.0.255 host 10.10.30.60 eq 554
HQ-DIST1(config-ext-nacl)# 20 permit udp 10.10.40.0 0.0.0.255 host 10.10.30.10 eq 53
HQ-DIST1(config-ext-nacl)# 30 permit udp 10.10.40.0 0.0.0.255 host 10.10.30.10 eq 123
HQ-DIST1(config-ext-nacl)# 40 deny ip any any log
HQ-DIST1(config-ext-nacl)# exit
HQ-DIST1(config)# interface vlan 40
HQ-DIST1(config-if)# ip access-group IOT-IN in
```

## Placement and direction

- **Extended ACL placement:** As **close to the source** as possible (`interface vlan 40` **`in`**) so unauthorized packets are dropped immediately before consuming core or WAN bandwidth.
- **Router perspective for `in` vs. `out`:** Stand **inside the router**:
  - **`in`:** Traffic arriving **into** the router from that interface (evaluated **before** routing lookup).
  - **`out`:** Traffic leaving **out of** the router through that interface (evaluated **after** routing lookup).

## Answers and established connections

Standard IOS ACLs are **stateless**—they inspect each packet independently. If you filter inbound on a return interface, you must either allow the return traffic (where source port = `443` and destination port = ephemeral) or use the TCP **`established`** keyword (matches TCP packets with `ACK` or `RST` flags set, permitting replies while blocking unsolicited `SYN` packets).

## Numbered and named, and editing

With named ACLs (and modern numbered ACLs via `ip access-list extended 100`), insert a missing line cleanly by sequence number without removing the ACL:
```cisco
HQ-DIST1(config)# ip access-list extended IOT-IN
HQ-DIST1(config-ext-nacl)# 15 permit icmp 10.10.40.0 0.0.0.255 host 10.10.30.60 echo
HQ-DIST1(config-ext-nacl)# no 20
```

## Troubleshoot with counters

Run **`show access-lists`** and **`show ip interface vlan 40 | include access list`**:
- **Fault 1: a line too high (shadowing):** Putting `10 permit ip any any` above `20 deny tcp ...` causes line 10 to match everything so line 20 shows `(0 matches)` forever! Always place **specific rules above general rules**.
- **Fault 2: the wrong direction:** Applying `IOT-IN` **`out`** on `Vlan40` instead of **`in`** checks packets heading *toward* the cameras (where source IP is the server, not `10.10.40.0/24`)—resulting in zero hits on rules 10–30 and dropping all return traffic at rule 40!
- **Fault 3: the wildcard:** Typing `10.10.40.0 255.255.255.0` (subnet mask instead of wildcard `0.0.0.255`) breaks matching completely.

### Use case: the camera with a secret second job

A compromised lobby IP camera attempts to SSH into NetCo's server VLAN (`10.10.30.0/24`) and phone home to an external C2 server. Because `IOT-IN` is applied inbound on `Vlan40` with explicit `deny ip any any log`, `show logging` and `show access-lists` immediately flag the blocked TCP 22 and outbound attempts before any lateral movement happens.

## Summary

Extended named ACLs give surgical control over source, destination, protocol, and port—place them close to the source, order specific lines first, and verify every rule using `show access-lists` hit counters.

## Key Takeaways

- Place **extended ACLs** as **close to the source** as possible.
- Order ACEs from **most specific** (top) to **most general** (bottom).
- Use **`show access-lists`** hit counters and **`show ip interface`** to confirm both rule order and `in`/`out` direction.

## Exercise

### Exercise 39 — A rule for the cameras

1. In Packet Tracer, place `Cam1 (10.10.40.10)` in VLAN 40, `NVR-Web (10.10.30.60)` in VLAN 30, and `PC1 (10.10.10.10)` in VLAN 10 behind `HQ-R1` / `HQ-DIST1`.
2. Build extended named ACL `IOT-IN` permitting `Cam1` to reach `10.10.30.60` on TCP `80`/`443` only, denying all other traffic from `10.10.40.0/24` with `log`, and apply it **`in`** on the VLAN 40 gateway interface.
3. Verify `Cam1` can open HTTP on `10.10.30.60`, cannot ping `10.10.30.60` or `10.10.10.10`, and check hit counters in `show access-lists`.

## Quiz

### Quiz 39 — Extended ACLs and troubleshooting

1. Where should an **Extended IPv4 ACL** normally be placed?
   - A. As close to the source as possible
   - B. As close to the destination as possible
   - C. Only on VTY lines
   - D. Only on Loopback0
2. Look at this ACL applied inbound on `G0/0`:
   ```cisco
   10 permit ip 10.10.10.0 0.0.0.255 any
   20 deny tcp host 10.10.10.20 host 10.10.30.50 eq 80
   ```
   What happens when `10.10.10.20` opens HTTP (port 80) to `10.10.30.50`?
   - A. Denied by line 20
   - B. Permitted by line 10 because ACLs stop at the first match
   - C. Dropped by implicit deny
   - D. Logged and dropped
3. Which command verifies which ACLs are currently applied inbound or outbound on `GigabitEthernet0/0`?
   - A. `show ip interface g0/0`
   - B. `show ip route`
   - C. `show mac address-table`
   - D. `show cdp neighbors`
4. Which TCP ACL keyword matches only return packets belonging to an already-opened TCP session (ACK or RST set)?
   - A. `eq 80`
   - B. `established`
   - C. `log`
   - D. `reflect`

### Quiz 39 — Answer key and explanations

1. **A** — Placing extended ACLs close to the source drops forbidden traffic immediately without wasting core bandwidth.
2. **B** — Line 10 matches all of `10.10.10.0/24` first, shadowing line 20 completely.
3. **A** — `show ip interface <int>` displays `Outgoing access list` and `Inbound access list`.
4. **B** — `established` matches TCP segments with the `ACK` or `RST` flag set, blocking unsolicited `SYN` packets.
