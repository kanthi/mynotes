# Lesson 02 — Build Your Lab and Master the IOS XE CLI

## Why this matters on the exam

CCNA simulation labs require you to navigate IOS/IOS XE modes smoothly, filter `show` output quickly under time pressure, and save configurations so your work survives a reload.

## Meet NetCo

**NetCo** operates a headquarters campus (**HQ**) connected to two branch offices (**Branch-1**, **Branch-2**) and dual ISPs. Throughout the course, you will configure `HQ-R1`, `HQ-R2`, `HQ-DIST1`, `HQ-DIST2`, `HQ-ACC1`, `HQ-ACC2`, `BR1-R1`, and `BR1-SW1`.

## An addressing plan that explains itself

Good engineers encode site, VLAN, and device role directly into IP addresses so any `show` output is self-documenting:
- **HQ (`10.10.<VLAN>.<Host>/24`):** VLAN 10 Users (`10.10.10.0/24`), VLAN 20 Voice (`10.10.20.0/24`), VLAN 30 Servers (`10.10.30.0/24`), VLAN 99 Management (`10.10.99.0/24`).
- **Branch-1 (`10.20.<VLAN>.<Host>/24`):** Same VLAN numbering pattern at site 20.
- **Point-to-point transit links:** `10.255.0.0/30`, `10.255.0.4/30`, etc.
- **Loopbacks:** `10.254.0.1/32` (`HQ-R1`), `10.254.0.2/32` (`HQ-R2`), `10.254.1.1/32` (`BR1-R1`).

## Choose and build your lab

- **Cisco Packet Tracer (free, lightweight):** Primary tool for this course. Runs natively on macOS, Linux, and Windows. Use **2911/4331** routers, **2960** access switches, and **3650** multilayer switches.
- **Cisco Modeling Labs — Free (CML-Free):** Runs real IOS XE virtual images (`IOSv`, `IOL`, `Cat8000v`) when you want authentic IOS XE behavior for OSPFv3, Ansible, or SCP/SFTP.

### The two budgets of CML-Free

CML-Free gives you two hard constraints to plan around:
1. **Node budget:** Up to **5 concurrent Cisco virtual nodes** per lab (enough for 2 routers + 2 switches + 1 Linux automation host).
2. **Host RAM/CPU budget:** Real IOS XE images need 512 MB–4 GB RAM each; use lightweight `IOL` / `IOL-L2` nodes instead of heavy `Cat8000v` when running on a 16 GB laptop.

## Reach the command line

- **Out-of-band Console:** Rollover/USB-C console cable (`9600 bps, 8-N-1, no flow control`). Works even when interfaces are down or unconfigured.
- **In-band SSH:** Encrypted TCP port 22 over the network once IP, RSA keys, and `line vty` are configured.

## Modes: the prompt tells you where you are

| Prompt | Mode | Command to Enter | What You Can Do |
|---|---|---|---|
| `Switch>` | User EXEC | Default login | Limited `show` commands, `ping`, `traceroute` |
| `Switch#` | Privileged EXEC | `enable` | All `show`, `debug`, `copy`, `reload` commands |
| `Switch(config)#` | Global Configuration | `configure terminal` | Hostname, VLANs, routing, global services |
| `Switch(config-if)#` | Interface Config | `interface g0/1` | IP address, switchport mode, `no shutdown` |
| `Switch(config-line)#` | Line Config | `line console 0` / `line vty 0 4` | Console/SSH login and timeout settings |

Use `exit` to move up one level, `end` (or `Ctrl+Z`) to jump directly back to Privileged EXEC (`#`), and prefix `do` (e.g., `do show ip interface brief`) to run EXEC commands from config mode.

## Let the device help you

- **`?` (Context-sensitive help):** Type `sh?` for commands starting with `sh`, or `show ip ?` for valid next keywords.
- **`Tab`:** Auto-completes unambiguous keywords.
- **Up/Down arrows (`Ctrl+P` / `Ctrl+N`):** Cycle through command history.
- **`Ctrl+A` / `Ctrl+E`:** Jump to the start or end of the current command line.

## Filter long output

Pipe `show` output to avoid scrolling through hundreds of lines:
- `show running-config | section interface` — prints each `interface` stanza and its indented subcommands.
- `show running-config | include ^interface|ip address` — prints only matching lines.
- `show ip interface brief | exclude unassigned` — hides unconfigured ports.
- `show running-config | begin line vty` — starts display from the first match onward.

## Two configurations: live and saved

- **`running-config` (RAM):** Active configuration currently controlling the device. Every CLI command takes effect immediately. Lost on power loss or reload.
- **`startup-config` (NVRAM):** Saved configuration loaded at boot. Save with `copy running-config startup-config` (or `write memory` / `wr`).

### The trap in the opposite direction

If you misconfigure a remote router and lock yourself out **without saving**, a reload restores the last working `startup-config`. Before risky remote changes, schedule a safety net with `reload in 10`; if your change works, cancel it with `reload cancel`.

### Use case: the switch that forgot everything

After a weekend power outage at NetCo HQ, `HQ-ACC2` boots up as `Switch>` with all ports back in VLAN 1. The engineer who provisioned it Friday tested connectivity and logged out—never running `copy running-config startup-config`. All 24 port assignments lived only in RAM.

## The baseline: what every device needs first

```cisco
Switch> enable
Switch# configure terminal
Switch(config)# hostname HQ-ACC1
HQ-ACC1(config)# no ip domain-lookup
HQ-ACC1(config)# enable secret NetCo#Enable26
HQ-ACC1(config)# service password-encryption
HQ-ACC1(config)# banner motd # Authorized NetCo personnel only. #
HQ-ACC1(config)# line console 0
HQ-ACC1(config-line)# logging synchronous
HQ-ACC1(config-line)# exec-timeout 5 0
HQ-ACC1(config-line)# exit
HQ-ACC1(config)# end
HQ-ACC1# copy running-config startup-config
```

`no ip domain-lookup` stops IOS from pausing 30 seconds trying to DNS-resolve mistyped commands. `logging synchronous` prevents console syslog messages from splitting the command you are typing.

## Verify, do not assume

Always follow configuration with verification:
- `show version` — IOS version, uptime, model, and configuration register (`0x2102`).
- `show running-config` vs. `show startup-config` — confirm changes are saved.
- `show ip interface brief` — quick overview of interface IP and L1/L2 status.

## Summary

Mastering CLI modes, output pipes, baseline hardening, and RAM-vs-NVRAM persistence turns IOS XE from an obstacle into a fast diagnostic tool.

## Key Takeaways

- Always read the prompt (`>`, `#`, `(config)#`, `(config-if)#`) before typing.
- `running-config` is volatile (RAM); `startup-config` persists across reloads (NVRAM).
- Use `| include`, `| exclude`, `| begin`, and `| section` to inspect long output rapidly.

## Exercise

### Exercise 02 — Give a new switch its first configuration

1. Open Cisco Packet Tracer and place one **2960 switch** (`HQ-ACC1`) and one **PC** connected via a **Console** cable (`RS-232` to `Console`).
2. Open the PC's **Terminal** (`9600, 8-N-1`) and enter Privileged EXEC (`enable`) and Global Config (`configure terminal`).
3. Apply the baseline: hostname `HQ-ACC1`, `no ip domain-lookup`, `enable secret`, `service password-encryption`, MOTD banner, and `logging synchronous` on `line console 0`.
4. Configure VLAN 99 management SVI (`interface vlan 99`, `ip address 10.10.99.11 255.255.255.0`, `no shutdown`) and default gateway (`ip default-gateway 10.10.99.1`).
5. Save with `copy running-config startup-config`, reload the switch (`reload`), and verify with `show running-config | section line con` and `show ip interface brief | exclude unassigned`.

## Quiz

### Quiz 02 — Lab and CLI

1. Where is `running-config` stored on a Cisco IOS XE switch?
   - A. Flash memory
   - B. NVRAM
   - C. RAM
   - D. ROM
2. Which pipe command displays the `line vty 0 4` block along with all indented commands underneath it?
   - A. `show running-config | include line vty`
   - B. `show running-config | section line vty`
   - C. `show running-config | exclude line vty`
   - D. `show running-config | count line vty`
3. What does `no ip domain-lookup` prevent on a lab router?
   - A. DNS forwarding for client PCs
   - B. The router attempting to resolve mistyped EXEC commands as hostnames
   - C. OSPF neighbor discovery
   - D. SSH reverse lookups
4. An engineer edits an ACL remotely and forgets to save before the router loses power. What happens after reboot?
   - A. The new ACL remains active
   - B. The router boots into ROMMON
   - C. The router loads the previous `startup-config` from NVRAM
   - D. All flash images are erased

### Quiz 02 — Answer key and explanations

1. **C** — `running-config` lives in volatile RAM; `startup-config` lives in NVRAM.
2. **B** — `| section` prints the matching header line and its entire indented child block.
3. **B** — Without `no ip domain-lookup`, typos in EXEC mode trigger a slow broadcast DNS lookup (`Translating "..."`).
4. **C** — Unsaved changes in RAM are discarded on power cycle; the device loads `startup-config` from NVRAM.
