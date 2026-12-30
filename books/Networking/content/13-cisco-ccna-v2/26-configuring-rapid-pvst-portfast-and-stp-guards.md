# Lesson 26 — Configuring Rapid PVST+, PortFast and STP Guards

## Why this matters on the exam

Never leave Root Bridge election to chance—an old 100 Mbps closet switch with a low MAC address could become root and drag all campus traffic across a bottleneck. CCNA tests Rapid PVST+ root placement, PortFast, and BPDU/Root/Loop Guard distinctions.

## Decide the root yourself

Enable Rapid PVST+ globally and pin root priorities explicitly (in multiples of `4096`):
```cisco
HQ-DIST1(config)# spanning-tree mode rapid-pvst
HQ-DIST1(config)# spanning-tree vlan 10,20 root primary
HQ-DIST1(config)# spanning-tree vlan 30,99 root secondary

HQ-DIST2(config)# spanning-tree mode rapid-pvst
HQ-DIST2(config)# spanning-tree vlan 30,99 root primary
HQ-DIST2(config)# spanning-tree vlan 10,20 root secondary
```
`root primary` sets priority to `24576` (or 4096 below the current root); `root secondary` sets `28672`. You can also set explicit numeric priority (`spanning-tree vlan 10 priority 4096`).

## Verify

Run **`show spanning-tree vlan 10`** and confirm `This bridge is the root` on `HQ-DIST1`, `Spanning tree enabled protocol rstp`, and `P2p Edge` on PortFast access ports.

## PortFast: the fast lane

End-user PCs and IP phones cannot cause switching loops, yet waiting 30 seconds for STP delays DHCP and PXE boot. **PortFast** transitions access ports straight to **Forwarding** on link-up and prevents user reboots from triggering Topology Change Notifications (TCNs):
```cisco
HQ-ACC1(config)# spanning-tree portfast default
! Or per interface:
HQ-ACC1(config-if)# spanning-tree portfast
```
*(Never enable plain `portfast` on switch-to-switch links!)*

## Three guards, three questions

### BPDU guard: "No switch is allowed here at all"
Applied on **edge / PortFast access ports**. If any BPDU arrives (someone plugged in a rogue switch), the port immediately shuts down into **`err-disabled`**:
```cisco
HQ-ACC1(config)# spanning-tree portfast bpduguard default
! Or per interface:
HQ-ACC1(config-if)# spanning-tree bpduguard enable
```

### Root guard: "A switch may be here, but it must not become root"
Applied on **distribution Designated Ports facing access/customer switches**. If a superior BPDU arrives, the port enters **`root-inconsistent`** (blocks traffic) and auto-recovers once superior BPDUs stop:
```cisco
HQ-DIST1(config-if)# spanning-tree guard root
```

### Loop guard: "I expect BPDUs here, and suddenly there are none"
Applied on **non-designated (Root/Alternate) inter-switch uplinks**. If a unidirectional fiber failure stops BPDUs from arriving on a blocked port, Loop Guard prevents it from transitioning to Forwarding by placing it in **`loop-inconsistent`**:
```cisco
HQ-ACC1(config)# spanning-tree loopguard default
```

### The comparison

| Feature | Where Placed | Trigger | Action / Recovery |
|---|---|---|---|
| **BPDU Guard** | Access / PortFast ports | Any BPDU received | **`err-disabled`** (manual bounce or `errdisable recovery`) |
| **Root Guard** | Designated ports toward access/edge switches | Superior BPDU received | **`root-inconsistent`** (auto-recovers when BPDUs stop) |
| **Loop Guard** | Root / Alternate inter-switch uplinks | BPDUs suddenly stop | **`loop-inconsistent`** (auto-recovers when BPDUs resume) |

## BPDU filter: the false friend

Enabling `spanning-tree bpdufilter enable` **per interface** disables sending *and* receiving BPDUs completely—effectively turning off STP on that port and risking catastrophic loops! (Global `spanning-tree portfast bpdufilter default` is safer because it falls back to normal STP if a BPDU arrives, but BPDU Guard is preferred.)

## Read inconsistent ports

Run **`show spanning-tree inconsistentports`** to list any ports blocked by `Root Inconsistent` or `Loop Inconsistent`.

### Use case: a trainee and an old switch

A trainee plugs a retired lab switch (with priority `4096` left over from a test) into a conference room wall jack on `HQ-ACC1`. Because `HQ-ACC1` has `spanning-tree portfast bpduguard default`, the port instantly trips to `err-disabled` before a single superior BPDU can disrupt NetCo's campus root election.

## Summary

Pin Root Bridges explicitly with Rapid PVST+, accelerate end-host links with PortFast, and enforce Layer 2 boundaries using BPDU Guard, Root Guard, and Loop Guard.

## Key Takeaways

- Always set **`spanning-tree mode rapid-pvst`** and pin primary/secondary roots explicitly.
- **BPDU Guard** = `err-disabled` on any BPDU (access ports); **Root Guard** = `root-inconsistent` on superior BPDU (downlinks); **Loop Guard** = `loop-inconsistent` on missing BPDUs (uplinks).
- Avoid per-interface `bpdufilter`—it silences STP and invites loops.

## Exercise

### Exercise 26 — Configure and protect the spanning tree

1. In Packet Tracer on your 3-switch NetCo triangle (`HQ-DIST1`, `HQ-DIST2`, `HQ-ACC1`), enable `spanning-tree mode rapid-pvst` on all three switches.
2. Pin `HQ-DIST1` as `root primary` for VLAN 10 and `HQ-DIST2` as `root secondary`.
3. Enable `spanning-tree portfast` and `spanning-tree bpduguard enable` on `HQ-ACC1 Fa0/1`. Plug an extra switch into `Fa0/1`, verify `err-disabled` with `show interfaces status err-disabled`, unplug the switch, and recover `Fa0/1`.

## Quiz

### Quiz 26 — Rapid PVST+ and guards

1. What state does a PortFast access port enter when **BPDU Guard** receives a BPDU?
   - A. `root-inconsistent`
   - B. `err-disabled`
   - C. `loop-inconsistent`
   - D. Forwarding
2. Which STP feature allows a downstream switch to remain connected on a Designated Port while preventing it from ever becoming the Root Bridge?
   - A. PortFast
   - B. BPDU Guard
   - C. Root Guard
   - D. Loop Guard
3. Which STP feature protects against unidirectional link failures where BPDUs stop arriving on an Alternate (blocking) port?
   - A. Loop Guard
   - B. BPDU Guard
   - C. PortFast
   - D. Root Primary
4. What Bridge Priority value does `spanning-tree vlan 10 root primary` typically set if all switches currently have default priority `32768`?
   - A. `0`
   - B. `4096`
   - C. `24576`
   - D. `28672`

### Quiz 26 — Answer key and explanations

1. **B** — BPDU Guard immediately shuts the port down into `err-disabled`.
2. **C** — Root Guard places a port into `root-inconsistent` only if a **superior** BPDU arrives.
3. **A** — Loop Guard stops a blocked port from erroneously moving to Forwarding when expected BPDUs vanish.
4. **C** — `root primary` sets `24576` (`32768 - 8192`); `root secondary` sets `28672` (`32768 - 4096`).
