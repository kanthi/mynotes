# Lesson 49 — Final Review and Mock Exam

## Why this matters on the exam

A timed, full-blueprint mock exam exposes exactly which of the five CCNA 200-301 v2.0 domains still leak points—so your final days of review target high-impact gaps instead of re-reading topics you already know.

## Domain 1: Network Infrastructure and Connectivity (25 %)

- **Models & Encapsulation (L03–04):** L2 MACs rewrite at every router; L3 IPs stay constant (without NAT); ARP Request = broadcast, Reply = unicast; TCP 3-way handshake vs. UDP; well-known ports.
- **Physical & Interfaces (L05–06):** UTP 100 m max; MMF (850 nm, ~300–550 m) vs. SMF (1310/1550 nm, 10+ km); duplex mismatch = late collisions (half) + CRC/runts (full); `err-disabled` bounce (`shut`/`no shut`).
- **Virtualization, IPv4/IPv6, Wireless & DHCP (L07–16):** Type 1 vs. Type 2 hypervisors, containers share host kernel; Magic Number (`256 - mask`), VLSM largest-first; IPv6 `2000::/3`, `fc00::/7`, `fe80::/10`, `ff00::/8`, EUI-64 (`FFFE` + flip bit 7), `ipv6 unicast-routing`; Wi-Fi 2.4 GHz (`1, 6, 11`), CAPWAP (UDP 5246/5247), Local (access) vs. FlexConnect (trunk), WPA3-SAE; DHCP DORA & `ip helper-address` on client-facing interface.

## Domain 2: Switching and Network Access (25 %)

- **VLANs, Trunks & EtherChannel (L17–19):** Learn Source MAC, forward Dest MAC; `dynamic auto + auto = access`; always use `allowed vlan add`; LACP `active + passive` works, `passive + passive` fails; `Po1(SU)` / `Po10(RU)`.
- **Inter-VLAN, Edge Ports, CDP/LLDP & STP (L20–26):** L3 switch requires `ip routing` + active VLAN port for SVI `up/up`; voice VLAN tagged + data untagged; PoE `802.3af` (15.4 W), `at` (30 W), `bt` (60/90 W); CDP (Cisco, on) vs. LLDP (`lldp run`); Rapid PVST+ lowest BID root, `PortFast` + `BPDU Guard` (`err-disabled`), `Root Guard` (`root-inconsistent`), `Loop Guard` (`loop-inconsistent`).

## Domain 3: IP Routing (20 %)

- **Routing Table & Static (L27–28):** **Longest Prefix Match** always wins forwarding; AD breaks identical-prefix ties (`C=0, S=1, eBGP=20, EIGRP=90, OSPF=110, IS-IS=115, RIP=120`); floating static needs higher AD; IPv6 static with `fe80::` next hop requires exit interface.
- **OSPFv2, OSPFv3 & FHRP (L29–32):** RID precedence (manual > Loopback > physical); `passive-interface` stops Hellos but advertises subnet; `auto-cost reference-bandwidth 10000`; MTU mismatch = `EXSTART`; OSPFv3 = interface-only (`ipv6 ospf 1 area 0`), `fe80::` next hops, 32-bit RID; HSRP (Active/Standby, preempt OFF by default) vs. VRRP (Master/Backup, preempt ON by default).

## Domain 4: Network Services and Security (20 %)

- **AAA, SCP/SFTP, NAT, DNS & VPN (L33–37):** SSHv2 + TACACS+ (TCP 49, full encryption, per-command authz) vs. RADIUS (UDP 1812/1813, password only, 802.1X); SCP/SFTP (TCP 22) + `verify /sha512`; NAT Inside Local vs. Inside Global + `overload`; DNS `A/AAAA/CNAME/MX/PTR/TXT`; IPsec ESP (Proto 50, encrypts) vs. AH (Proto 51, no encryption), GRE over IPsec for OSPF multicast.
- **ACLs & L2 Security (L38–41):** Top-down first-match, implicit `deny any`, wildcard = `255 - mask`, standard near destination (`access-class` on VTY), extended near source; Port Security (`protect`/`restrict`/`shutdown`), DHCP Snooping (`trust` on uplinks), DAI (uses snooping binding table + ARP ACLs for static hosts), Storm Control, IPv6 RA Guard.

## Domain 5: AI, and Network Operations and Management (10 %)

- **Agentic AI & Prompting (L42–43):** LLM vs. RAG vs. Agentic AI; read-only default + human-in-the-loop guardrails; 5-part prompts (Role, Context, Task, Constraints, Format); **sanitize all secrets/keys/public IPs** before external AI; verify every AI CLI claim.
- **IaC, SNMP/Syslog & Ansible (L44–46):** Catalyst Center (on-prem) vs. Meraki (cloud); Northbound vs. Southbound APIs; REST `GET/POST/PUT/PATCH/DELETE`; JSON vs. YAML; SNMPv3 `authPriv`; Syslog `0–7` (`logging trap N` sends `0..N`) + NTP sync; Ansible agentless SSH push, `--check --diff`, idempotency.

## After the mock exam: evaluate

Score your 40-question mock exam by domain:
- **≥85% overall (≥34/40) and ≥75% in every domain:** You are ready to schedule the live exam.
- **70–84%:** Focus 3–5 days exclusively on any domain below 75% and re-do its Packet Tracer exercises.
- **<70%:** Re-read missed lessons, drill subnetting and `show` output interpretation daily, then retake the mock exam.

### Use case: from 68 % to a five-day plan

A candidate scores **27/40 (67.5%)** on Attempt 1: Domain 1 (9/10), Domain 2 (8/10), Domain 3 (4/8 — weak on OSPFv3 & HSRP), Domain 4 (4/8 — weak on DAI & ACL placement), Domain 5 (2/4). Five-day sprint: Days 1–2 drill Lessons 29–32 in Packet Tracer; Days 3–4 drill Lessons 38–41; Day 5 review Lessons 42–46 and retake the mock → jumps to **36/40 (90%)**.

## Summary

Use the 40-question weighted mock exam below under a strict **40-minute timer** (no notes, no peeking) to validate exam readiness across all five CCNA 200-301 v2.0 domains.

## Key Takeaways

- Treat the mock exam like test day: 40 questions in **40 minutes**, zero going back.
- Grade by domain weight so you fix your weakest high-weight domain first.
- Every missed question points to an exact lesson number in this course for instant review.

## Quiz

### Quiz 49 — Mock exam: 40 questions

*(Weighted to match the CCNA 200-301 v2.0 blueprint: Q1–Q10 Domain 1 [25%], Q11–Q20 Domain 2 [25%], Q21–Q28 Domain 3 [20%], Q29–Q36 Domain 4 [20%], Q37–Q40 Domain 5 [10%]. 3 attempts allowed.)*

**Domain 1: Network Infrastructure and Connectivity (Q1–Q10)**

1. When a router forwards an IPv4 packet between two Ethernet LANs (without NAT), which fields are modified?
   - A. Source IP and Destination IP
   - B. Source MAC, Destination MAC, FCS, and IP TTL
   - C. TCP Source Port and Destination Port
   - D. Only the VLAN ID
2. What is the maximum standardized cable length for 10GBASE-T over Cat6a UTP copper?
   - A. 55 meters
   - B. 100 meters
   - C. 300 meters
   - D. 550 meters
3. A switch port is hardcoded `speed 100` / `duplex full` while the attached PC NIC is set to `auto`. Which counters rise on the **switch** port?
   - A. Output drops only
   - B. CRC errors and runts
   - C. Giants only
   - D. Zero errors
4. What is the network ID and broadcast address of `172.16.45.200/26`?
   - A. `172.16.45.128` and `172.16.45.191`
   - B. `172.16.45.192` and `172.16.45.255`
   - C. `172.16.45.192` and `172.16.45.223`
   - D. `172.16.45.0` and `172.16.45.255`
5. Which tightest summary route covers `10.10.24.0/24`, `10.10.25.0/24`, `10.10.26.0/24`, and `10.10.27.0/24`?
   - A. `10.10.24.0/21`
   - B. `10.10.24.0/22`
   - C. `10.10.24.0/23`
   - D. `10.10.0.0/16`
6. What is the Modified EUI-64 Interface ID for MAC address `001a.2b3c.4d5e`?
   - A. `001a:2bff:fe3c:4d5e`
   - B. `021a:2bff:fe3c:4d5e`
   - C. `021a:2bfe:ff3c:4d5e`
   - D. `001a:2b3c:fffe:4d5e`
7. IPv6 hosts on VLAN 10 have only `fe80::` addresses even though `HQ-R1 G0/0` has `2001:db8:10::1/64` configured and is `up/up`. What is most likely missing on `HQ-R1`?
   - A. `ip routing`
   - B. `ipv6 unicast-routing`
   - C. `ip helper-address`
   - D. `spanning-tree portfast`
8. Using the Rules of 3 and 10 (`0 dBm = 1 mW`), what is `23 dBm` in milliwatts?
   - A. `50 mW`
   - B. `100 mW`
   - C. `200 mW`
   - D. `500 mW`
9. Which UDP ports are used by CAPWAP between a Cisco Lightweight AP and a WLC?
   - A. UDP 67 and 68
   - B. UDP 161 and 162
   - C. UDP 5246 and 5247
   - D. UDP 1812 and 1813
10. Where must `ip helper-address 10.10.30.10` be configured so VLAN 10 clients can reach a DHCP server in VLAN 30?
    - A. On the DHCP server's VLAN 30 SVI
    - B. On the client-facing VLAN 10 router interface / SVI
    - C. On every access switch port
    - D. In global configuration mode

**Domain 2: Switching and Network Access (Q11–Q20)**

11. What happens to access ports assigned to VLAN 30 if an administrator runs `no vlan 30` without reassigning those ports?
    - A. They revert automatically to VLAN 1
    - B. They become inactive/orphaned and stop forwarding traffic
    - C. They convert to trunk ports
    - D. They enter `err-disabled`
12. Two directly connected switches have `switchport mode dynamic auto` on both ends of a link. What mode does the link form?
    - A. Trunk
    - B. Access
    - C. LACP Port-Channel
    - D. Routed L3
13. Which command safely adds VLAN 70 to an active trunk without dropping existing VLANs?
    - A. `switchport trunk allowed vlan 70`
    - B. `switchport trunk allowed vlan add 70`
    - C. `switchport trunk native vlan 70`
    - D. `switchport access vlan 70`
14. Which LACP mode pairing will **NOT** form an EtherChannel?
    - A. `active` + `active`
    - B. `active` + `passive`
    - C. `passive` + `passive`
    - D. All LACP pairings form a bundle
15. On a Cisco 3650 multilayer switch, `interface vlan 10` and `interface vlan 20` are both `up/up`, yet hosts in VLAN 10 cannot ping hosts in VLAN 20. What command is missing?
    - A. `ipv6 unicast-routing`
    - B. `ip routing`
    - C. `switchport mode trunk`
    - D. `lldp run`
16. What is the maximum power a switch port supplies under IEEE `802.3at` (PoE+)?
    - A. `15.4 W`
    - B. `30.0 W`
    - C. `60.0 W`
    - D. `90.0 W`
17. What switch port configuration is required for a Cisco AP running in **FlexConnect (local switching)** mode?
    - A. Access port in VLAN 1
    - B. 802.1Q trunk with AP management as native VLAN and local client VLANs allowed
    - C. Routed L3 port (`no switchport`)
    - D. Half-duplex 100 Mbps access port
18. Which command shows the **management IP address** and **IOS version** of a directly attached Cisco neighbor?
    - A. `show cdp neighbors`
    - B. `show cdp neighbors detail`
    - C. `show mac address-table`
    - D. `show interfaces trunk`
19. In Rapid STP (802.1w), what are the three port states?
    - A. Blocking, Listening, Forwarding
    - B. Discarding, Learning, Forwarding
    - C. Disabled, Learning, Forwarding
    - D. Listening, Blocking, Learning
20. Which STP feature places a PortFast access port into `err-disabled` if any BPDU arrives?
    - A. Root Guard
    - B. Loop Guard
    - C. BPDU Guard
    - D. BPDU Filter

**Domain 3: IP Routing (Q21–Q28)**

21. A router has `S 10.20.0.0/16 via 172.16.1.1` and `O 10.20.10.0/24 via 172.16.2.1`. Where does it forward a packet to `10.20.10.50`?
    - A. `172.16.1.1` (lower AD)
    - B. `172.16.2.1` (longest prefix match `/24`)
    - C. Load-balanced across both
    - D. Dropped
22. Which static route acts as a floating backup behind an OSPF-learned route (AD 110)?
    - A. `ip route 10.20.10.0 255.255.255.0 10.255.0.6 90`
    - B. `ip route 10.20.10.0 255.255.255.0 10.255.0.6 120`
    - C. `ip route 10.20.10.0 255.255.255.0 10.255.0.6 1`
    - D. `ip route 10.20.10.0 255.255.255.0 10.255.0.6 105`
23. Which IPv6 static route syntax is valid when using a link-local next hop?
    - A. `ipv6 route 2001:db8:20::/64 fe80::2`
    - B. `ipv6 route 2001:db8:20::/64 g0/1 fe80::2`
    - C. `ipv6 route 2001:db8:20::/64 255.255.255.0 fe80::2`
    - D. `ip route 2001:db8:20::/64 g0/1 fe80::2`
24. A router has `Loopback0 = 10.254.0.1`, `G0/0 = 203.0.113.2`, and no manual `router-id`. Which IP becomes its OSPFv2 Router ID?
    - A. `203.0.113.2`
    - B. `10.254.0.1`
    - C. `0.0.0.1`
    - D. `224.0.0.5`
25. Two OSPF neighbors are stuck in `EXSTART`. What is the most likely cause?
    - A. Different OSPF process IDs
    - B. Interface MTU mismatch
    - C. Passive interface on one side
    - D. Wrong Area ID
26. How is classic OSPFv3 enabled on a router interface?
    - A. `network 2001:db8::/32 area 0`
    - B. `ipv6 ospf 1 area 0` under interface config
    - C. `ip ospf 1 area 0` under interface config
    - D. Automatically enabled by `ipv6 unicast-routing`
27. What type of address appears as the next hop in `show ipv6 route ospf`?
    - A. Global Unicast (`2000::/3`)
    - B. Link-Local (`fe80::/10`)
    - C. Unique Local (`fd00::/8`)
    - D. Multicast (`ff02::5`)
28. In `show standby brief`, `HQ-DIST1` has `Pri 110`, blank `P`, and `State Standby` while `HQ-DIST2` (`Pri 100`) is `Active`. Why hasn't `HQ-DIST1` taken over?
    - A. HSRP elects the lower priority
    - B. `standby <grp> preempt` is not configured on `HQ-DIST1`
    - C. VRRP is overriding HSRP
    - D. HSRP v2 disables priority

**Domain 4: Network Services and Security (Q29–Q36)**

29. Which protocol uses **TCP port 49**, encrypts the **entire packet body**, and supports per-command CLI authorization?
    - A. RADIUS
    - B. TACACS+
    - C. SNMPv3
    - D. Syslog
30. Which step must be performed after copying an IOS XE `.bin` image over SCP to `flash:` and before reloading?
    - A. `erase nvram:`
    - B. Verify the image checksum (`verify /sha512` or `/md5`)
    - C. Disable `ip ssh version 2`
    - D. Clear the MAC address table
31. Only 2 hosts can reach the Internet at once through a 2-IP NAT pool. Which keyword is missing from `ip nat inside source list 1 pool PUB`?
    - A. `static`
    - B. `overload`
    - C. `inside`
    - D. `established`
32. Which DNS record type maps a hostname to an **IPv6** address?
    - A. `A`
    - B. `AAAA`
    - C. `PTR`
    - D. `MX`
33. Why is **GRE** commonly paired with **IPsec** on site-to-site WAN links?
    - A. To replace AES encryption
    - B. To carry multicast dynamic routing (like OSPF) inside the encrypted tunnel
    - C. To eliminate IP addresses
    - D. To run over TCP 443
34. What is the wildcard mask for a `/27` (`255.255.255.224`) subnet?
    - A. `0.0.0.224`
    - B. `0.0.0.31`
    - C. `0.0.0.63`
    - D. `0.0.0.15`
35. After enabling `ip dhcp snooping` and `ip dhcp snooping vlan 10`, no PCs on VLAN 10 get IP addresses. What was forgotten?
    - A. `ip dhcp snooping trust` on the uplink to the DHCP server
    - B. `switchport port-security` on the uplink
    - C. `ip arp inspection vlan 10`
    - D. `no ip domain-lookup`
36. What attack does **IPv6 RA Guard** (`device-role host`) block on user access ports?
    - A. MAC flooding
    - B. Rogue endpoints advertising themselves as IPv6 default routers
    - C. TCP SYN floods
    - D. Rogue IPv4 DHCP offers

**Domain 5: AI, and Network Operations and Management (Q37–Q40)**

37. What is the primary role of **RAG (Retrieval-Augmented Generation)** in AI-assisted NetOps?
    - A. Replacing OSPF with neural routing
    - B. Grounding AI answers in verified internal runbooks, configs, and vendor docs to reduce hallucinations
    - C. Encrypting SNMPv2c strings
    - D. Bypassing TACACS+ approval
38. Before pasting a Cisco router config into an external generative AI tool for troubleshooting help, what must you do first?
    - A. Enable `debug all`
    - B. Sanitize/redact all secrets, password hashes, TACACS+/SNMP keys, and sensitive real IPs/PII
    - C. Convert the config to binary
    - D. Remove all `interface` commands
39. If a switch is configured with `logging trap 3` (`errors`), which Syslog severity levels are sent to the Syslog server?
    - A. Only level 3
    - B. Levels 0, 1, 2, and 3
    - C. Levels 3, 4, 5, 6, and 7
    - D. Levels 0 through 7
40. What does `ansible-playbook -i inventory.yml ntp.yml --check --diff` accomplish?
    - A. Immediately pushes and saves NTP configs to all switches
    - B. Runs a dry-run simulation showing exact before/after diffs without modifying devices
    - C. Installs an Ansible agent onto every switch's flash
    - D. Erases `startup-config` on non-compliant hosts

### Quiz 49 — Answer key and explanations

1. **B** (L03) — Routers rewrite L2 MACs/FCS and decrement TTL; L3 IPs stay constant without NAT.
2. **B** (L05) — Cat6a supports 10GBASE-T up to 100 meters.
3. **B** (L06) — Full-duplex side logs CRC errors and runts when the peer falls back to half-duplex.
4. **B** (L09) — `/26` block = 64 (`0, 64, 128, 192`); `.200` is in `192–255`.
5. **B** (L10) — Four contiguous `/24`s starting on multiple of 4 (`24`) summarize to `/22`.
6. **B** (L12) — Insert `FFFE` and flip bit 7 (`00` → `02`).
7. **B** (L12) — Routers do not transmit IPv6 RAs without `ipv6 unicast-routing`.
8. **C** (L13) — `20 dBm = 100 mW`, `+3 dB` doubles it to `200 mW`.
9. **C** (L14) — CAPWAP uses UDP 5246 (Control) and UDP 5247 (Data).
10. **B** (L16) — `ip helper-address` belongs on the client-facing router interface/SVI.
11. **B** (L17) — Deleting a VLAN orphans its access ports until recreated or reassigned.
12. **B** (L18) — `dynamic auto` + `dynamic auto` falls back to access mode.
13. **B** (L18) — Always include `add` to append without overwriting.
14. **C** (L19) — LACP requires at least one `active` end (`passive + passive` never bundles).
15. **B** (L20) — Multilayer switches require `ip routing` to route between SVIs.
16. **B** (L21) — `802.3at` (PoE+) supplies up to `30.0 W` per port.
17. **B** (L22) — FlexConnect switches client VLANs locally over an 802.1Q trunk.
18. **B** (L23) — `show cdp neighbors detail` shows management IPs and IOS versions.
19. **B** (L25) — RSTP states are Discarding, Learning, and Forwarding.
20. **C** (L26) — BPDU Guard trips `err-disabled` on any received BPDU.
21. **B** (L27) — Longest prefix match (`/24` > `/16`) always overrides AD.
22. **B** (L28) — Floating static backup for OSPF (AD 110) must use AD > 110 (`120`).
23. **B** (L28) — Link-local next hops require specifying the exit interface (`g0/1 fe80::2`).
24. **B** (L29) — Any active Loopback beats all physical interfaces for OSPF RID.
25. **B** (L30) — MTU mismatch hangs OSPF neighbors in `EXSTART`/`EXCHANGE`.
26. **B** (L31) — OSPFv3 is activated per interface (`ipv6 ospf 1 area 0`).
27. **B** (L31) — OSPFv3 uses `fe80::` link-local addresses as next hops.
28. **B** (L32) — HSRP disables preemption by default; blank `P` confirms `preempt` is missing.
29. **B** (L33) — TACACS+ uses TCP 49, encrypts the entire body, and separates A-A-A.
30. **B** (L34) — Always verify SHA-512/MD5 before reloading into a new image.
31. **B** (L35) — `overload` enables PAT so thousands of hosts share the pool/IP.
32. **B** (L36) — `AAAA` maps hostname → IPv6 address.
33. **B** (L37) — GRE carries multicast OSPF Hellos; IPsec encrypts the GRE tunnel.
34. **B** (L38) — `255 - 224 = 31` → `0.0.0.31`.
35. **A** (L40) — All ports default to untrusted under DHCP Snooping until the uplink is trusted.
36. **B** (L41) — IPv6 RA Guard blocks rogue ICMPv6 Router Advertisements on host ports.
37. **B** (L42) — RAG retrieves real internal/vendor docs into prompt context to curb hallucinations.
38. **B** (L43) — Always sanitize secrets, hashes, keys, and sensitive IPs/PII first.
39. **B** (L45) — Syslog level `3` logs levels `0, 1, 2, and 3` (most severe through level 3).
40. **B** (L46) — `--check --diff` performs a safe dry run and displays config diffs without applying changes.
