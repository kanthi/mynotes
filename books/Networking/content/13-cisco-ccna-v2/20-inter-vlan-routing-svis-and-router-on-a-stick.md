# Lesson 20 — Inter-VLAN Routing with SVIs and Router-on-a-Stick

## Why this matters on the exam

Hosts in different VLANs cannot communicate without Layer 3 routing. CCNA tests configuring and troubleshooting both **Router-on-a-Stick (ROAS)** dot1Q subinterfaces and **Layer 3 Switch SVIs** (including `ip routing` and SVI up/up prerequisites).

## The gateway of a VLAN

Every VLAN maps to one IP subnet, and every host in that VLAN needs a Layer 3 **default gateway** inside that subnet—provided either by a router subinterface (ROAS) or by a Switch Virtual Interface (**SVI**) on a multilayer switch.

## Router-on-a-stick

A single physical router interface connects to a switch **trunk** port and splits into logical **802.1Q subinterfaces** (one per VLAN):

```cisco
BR1-R1(config)# interface g0/0
BR1-R1(config-if)# no shutdown
BR1-R1(config-if)# interface g0/0.10
BR1-R1(config-subif)# encapsulation dot1Q 10
BR1-R1(config-subif)# ip address 10.20.10.1 255.255.255.0
BR1-R1(config-subif)# interface g0/0.20
BR1-R1(config-subif)# encapsulation dot1Q 20
BR1-R1(config-subif)# ip address 10.20.20.1 255.255.255.0
BR1-R1(config-subif)# interface g0/0.99
BR1-R1(config-subif)# encapsulation dot1Q 99 native
BR1-R1(config-subif)# ip address 10.20.99.1 255.255.255.0
```
- The physical parent interface (`g0/0`) has **no IP address** and **must** have `no shutdown`.
- The `encapsulation dot1Q <vlan>` command must come **before** `ip address`.
- Subinterface numbers (`.10`, `.20`) are locally arbitrary, but matching the VLAN ID avoids mistakes.

## SVIs on a Layer 3 switch

In NetCo HQ, `HQ-DIST1` (Cisco 3650) routes between VLANs directly in hardware ASICs using **SVIs**—far faster and without the single-link bottleneck of ROAS:

```cisco
HQ-DIST1(config)# ip routing
HQ-DIST1(config)# vlan 10
HQ-DIST1(config-vlan)# name USERS
HQ-DIST1(config-vlan)# vlan 30
HQ-DIST1(config-vlan)# name SERVERS
HQ-DIST1(config-vlan)# exit
HQ-DIST1(config)# interface vlan 10
HQ-DIST1(config-if)# ip address 10.10.10.1 255.255.255.0
HQ-DIST1(config-if)# no shutdown
HQ-DIST1(config)# interface vlan 30
HQ-DIST1(config-if)# ip address 10.10.30.1 255.255.255.0
HQ-DIST1(config-if)# no shutdown
```

## One line decides: `ip routing`

On a Catalyst 3650/3560 multilayer switch, Layer 3 routing is **disabled by default** until you enter **`ip routing`** in global config! Without it, SVIs can be pinged from their own VLAN, but the switch will **never** forward packets between VLAN 10 and VLAN 30.

## When is an SVI up?

For `interface vlan X` to show **`up / up`** (not `up / down`), **all four** conditions must be true:
1. VLAN `X` exists in the VLAN database (`show vlan brief`) and is `active`.
2. `interface vlan X` is administratively up (`no shutdown`).
3. At least **one Layer 2 access port OR trunk port** carrying VLAN `X` is `up/up` and in **STP forwarding** state (unless `no autostate` is configured).

### Case: the lab VLAN that does not start

An engineer creates `interface vlan 60` (`10.10.60.1/24`, `no shutdown`) on `HQ-DIST1` to pre-test a new lab subnet, but `show ip interface brief` shows `Vlan60 up / down` and `show ip route` has no `10.10.60.0/24` entry. Why? No active access port or forwarding trunk carries VLAN 60 yet! Once a port is assigned to VLAN 60 (or allowed on an active trunk), `Vlan60` flips to `up / up`.

## Troubleshooting order

1. Check `show ip interface brief`: Are all subinterfaces / SVIs `up / up`?
2. Check `show ip route connected`: Do both VLAN subnets appear in the routing table? (If not on L3 switch, check `ip routing`!)
3. Check `show interfaces trunk`: Is the switch port facing the router a trunk allowing both VLANs, with matching native VLAN?
4. Check `show running-config interface g0/0.10`: Does `encapsulation dot1Q <id>` match the actual VLAN ID?

### Use case: a law office separates its accounting

A law office splits its flat LAN into VLAN 10 (`STAFF`) and VLAN 20 (`ACCOUNTING`) on a single 2960 switch connected to a 4331 router. After configuring ROAS, `STAFF` and `ACCOUNTING` can ping their own gateways, yet cannot reach each other's shared printer. `show interfaces trunk` reveals the switch uplink to `R1` was left in `access` mode instead of `trunk`. Changing the switch uplink to `switchport mode trunk` restores inter-VLAN routing immediately.

## Summary

Router-on-a-stick fits small branches with a router and L2 switch; multilayer switch SVIs with `ip routing` provide wire-speed inter-VLAN routing in campus cores.

## Key Takeaways

- On a Layer 3 switch, **`ip routing`** is required to forward traffic between SVIs.
- An SVI stays **`up / down`** until its VLAN exists and at least one forwarding L2 access or trunk port carries it.
- On ROAS, the parent physical interface needs `no shutdown` (and no IP), and the connected switch port must be an 802.1Q **trunk**.

## Exercise

### Exercise 20 — Two ways to route between VLANs

1. **Part A (ROAS):** In Packet Tracer, connect `BR1-SW1 (2960)` trunk `G0/1` to `BR1-R1 (2911)` `G0/0`. Create VLANs 10 and 20 with PCs in each, configure `G0/0.10` and `G0/0.20` on `BR1-R1`, and verify ping between PCs.
2. **Part B (SVIs):** Place a **3650 multilayer switch** (`HQ-DIST1`), create VLANs 10 and 30, configure `interface vlan 10` and `interface vlan 30`, enable `ip routing`, connect two PCs, and verify with `show ip route` and end-to-end ping.

## Quiz

### Quiz 20 — Inter-VLAN routing

1. On a Cisco 3650 multilayer switch, VLAN 10 and VLAN 20 SVIs are both `up/up`, yet hosts in VLAN 10 cannot ping hosts in VLAN 20. Which global command is most likely missing?
   - A. `ipv6 unicast-routing`
   - B. `ip routing`
   - C. `switchport mode trunk`
   - D. `spanning-tree portfast`
2. Why does `interface vlan 50` show `up / down` right after creating VLAN 50 and running `no shutdown` on the SVI?
   - A. The SVI needs `encapsulation dot1Q 50`
   - B. No active L2 access or trunk port is currently forwarding for VLAN 50
   - C. `ip helper-address` is missing
   - D. The switch needs a reload
3. On a Router-on-a-Stick interface `G0/0.10`, what must be configured before assigning an IPv4 address?
   - A. `switchport access vlan 10`
   - B. `encapsulation dot1Q 10`
   - C. `channel-group 10 mode active`
   - D. `ip nat inside`
4. What happens to `G0/0.10` and `G0/0.20` if someone enters `shutdown` on the physical parent interface `G0/0`?
   - A. Subinterfaces stay `up/up`
   - B. Both subinterfaces immediately go `administratively down / down`
   - C. Only VLAN 1 goes down
   - D. Traffic fails over to VLAN 99

### Quiz 20 — Answer key and explanations

1. **B** — Catalyst multilayer switches require `ip routing` globally to route packets between SVIs.
2. **B** — By default (autostate), an SVI requires at least one active, STP-forwarding port carrying that VLAN.
3. **B** — IOS rejects `ip address` on a subinterface until `encapsulation dot1Q <vlan>` is configured.
4. **B** — All logical subinterfaces inherit the administrative and physical link state of their parent interface.
