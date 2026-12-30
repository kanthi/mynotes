# Lesson 06 — Diagnosing Interfaces: Speed, Duplex, Errors and err-disabled

## Why this matters on the exam

Interface troubleshooting exhibits (`show interfaces`, `show interfaces status`, `show interfaces counters errors`) appear across Domains 1 and 2. You must recognize duplex mismatches, physical errors, and `err-disabled` recovery instantly.

## Duplex and speed

- **Half-duplex:** Transmit or receive one direction at a time (CSMA/CD collisions possible).
- **Full-duplex:** Simultaneous transmit and receive on separate pairs; zero collisions.
- **Auto-negotiation:** Both ends advertise capabilities and agree on the highest common speed/duplex. If one side is hardcoded (`speed 100`, `duplex full`) and the other stays on `auto`, the auto side senses 100 Mbps speed via parallel detection but falls back to **half-duplex**—creating a duplex mismatch.

## Read the status table

```text
HQ-ACC1# show interfaces status
Port      Name               Status       Vlan       Duplex  Speed Type
Gi0/1     Uplink-DIST1       connected    trunk      a-full a-1000 10/100/1000BaseTX
Fa0/12    Scanner-Floor2     connected    10           full    100 10/100BaseTX
Fa0/13    Desk-14            err-disabled 10           auto   auto 10/100BaseTX
Fa0/14    Unused             disabled     10           auto   auto 10/100BaseTX
```
Prefix `a-` (`a-full`, `a-1000`) means **auto-negotiated**; absence of `a-` (`full`, `100`) means **manually hardcoded**.

## The fingerprint of a duplex mismatch

- **Half-duplex side:** High **collisions** and **late collisions** (collisions detected after the first 64 bytes/512 bits).
- **Full-duplex side:** Rising **CRC**, **runts**, and **input errors** (frames truncated mid-transmission by the half-duplex peer).

## The error counters

Inspect `show interfaces f0/12`:
- **Runts:** Frames smaller than 64 bytes (collisions or bad NIC).
- **Giants:** Frames larger than 1518 bytes (MTU/jumbo frame mismatch).
- **CRC / Input errors:** Corrupted FCS—bad cable, EMI, dirty fiber, or duplex mismatch.
- **Late collisions:** Duplex mismatch or cable exceeding 100 meters.
- **Output drops:** Interface congestion (egress queue full), not a cabling fault.

## Interface states: read both words

`show ip interface brief` and `show interfaces` display **Line Status (L1) / Line Protocol (L2)**:

| State | Meaning | Common Cause |
|---|---|---|
| `up / up` | Operational | Normal |
| `administratively down / down` | Manually shut | `shutdown` configured |
| `down / down` | Layer 1 failure | Unplugged cable, dead NIC, bad SFP, speed mismatch |
| `up / down` | Layer 1 OK, Layer 2 failed | Encapsulation mismatch, keepalive failure, clock rate |

## err-disabled: the port that protects you

When a switch security feature triggers (BPDU Guard, Port Security violation, DHCP Snooping rate limit, EtherChannel misconfig), IOS places the port in **`err-disabled`** (`down/down`) to protect the network.

Diagnose and recover:
```cisco
HQ-ACC1# show interfaces status err-disabled
HQ-ACC1(config)# interface f0/13
HQ-ACC1(config-if)# shutdown
HQ-ACC1(config-if)# no shutdown
```
Or enable automatic recovery after fixing the underlying cause:
```cisco
HQ-ACC1(config)# errdisable recovery cause bpduguard
HQ-ACC1(config)# errdisable recovery interval 300
```

### Use case: the scan that takes four minutes

NetCo's Floor 2 flatbed scanner takes 4 minutes to upload a 5 MB PDF. `show interfaces status` shows `Fa0/12` is `full / 100` (hardcoded) while the scanner NIC is set to `auto`, leaving the scanner at `half / 100`. `show interfaces f0/12` confirms rising CRC errors and runts. Switching `Fa0/12` back to `speed auto` and `duplex auto` drops upload time to 2 seconds.

## Summary

Reading both status words, checking `a-` prefixes, correlating CRC/late-collision counters, and inspecting `err-disabled` causes isolate Layer 1/2 interface faults in seconds.

## Key Takeaways

- Hardcoding `speed 100` and `duplex full` on only one side causes a duplex mismatch with an `auto` peer.
- **Late collisions** (half-duplex side) + **CRC/runts** (full-duplex side) = duplex mismatch.
- Recover an `err-disabled` port with `shutdown` followed by `no shutdown` after removing the fault.

## Exercise

### Exercise 06 — Three slow or dead ports

1. In Packet Tracer, connect three PCs to `HQ-ACC1` (`Fa0/1`, `Fa0/2`, `Fa0/3`).
2. Break all three intentionally: hardcode `Fa0/1` to `speed 100` and `duplex full` while leaving `PC1` on auto; run `shutdown` on `Fa0/2`; enable `spanning-tree bpduguard enable` on `Fa0/3` and plug another switch into `Fa0/3` to trigger `err-disabled`.
3. Diagnose all three with `show interfaces status`, `show interfaces status err-disabled`, and `show interfaces`, then repair each port cleanly.

## Quiz

### Quiz 06 — Diagnosing interfaces

1. A Cisco switch port shows `Fa0/5 connected 10 full 100` while the attached server NIC is set to auto-negotiate. What duplex does the server typically fall back to?
   - A. Full-duplex
   - B. Half-duplex
   - C. Err-disabled
   - D. 1000 Mbps full-duplex
2. Which counter combination on a full-duplex switch port strongly indicates a duplex mismatch?
   - A. Output drops only
   - B. Rising CRC errors and runts
   - C. Giant frames only
   - D. Zero errors with `administratively down`
3. What does `GigabitEthernet0/1 is administratively down, line protocol is down` indicate?
   - A. The cable is unplugged
   - B. The interface has the `shutdown` command configured
   - C. BPDU Guard tripped the port
   - D. Duplex mismatch
4. After unplugging a rogue switch that triggered BPDU Guard on `Fa0/8`, which commands manually restore the port?
   - A. `clear counters f0/8`
   - B. `shutdown` then `no shutdown` on `Fa0/8`
   - C. `reload` the switch
   - D. `no switchport` on `Fa0/8`

### Quiz 06 — Answer key and explanations

1. **B** — When a peer hardcodes 100/full and stops auto-negotiation, the auto side detects 100 Mbps speed and defaults to **half-duplex**.
2. **B** — The half-duplex side aborts frames mid-flight (causing runts and CRC errors on the full-duplex receiver).
3. **B** — `administratively down` always means the interface is shut down in configuration.
4. **B** — Bouncing an `err-disabled` interface (`shutdown` / `no shutdown`) clears the error state once the trigger is removed.
