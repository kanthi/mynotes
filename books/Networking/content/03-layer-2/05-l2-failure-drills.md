---
title: L2 Failure Drills
---

# L2 Failure Drills

Layer 2 failures degrade networks faster and more obscurely than Layer 3 routing outages because Ethernet has no TTL, broadcasts amplify across every port in a VLAN, and silent drops inside a link bundle or VLAN trunk leave control-plane hellos intact. Running repeatable fault-injection drills in isolated Linux namespaces builds diagnostic precision before an incident hits production.

## Diagnostic Baseline Commands

Keep these four inspection primitives ready during every Layer 2 incident:

```bash
# 1. Inspect bridge ports, STP states, and VLAN memberships
bridge -d link show
bridge vlan show

# 2. Watch real-time MAC learning and flapping events
bridge monitor fdb

# 3. Inspect NIC hardware counters (CRC, RX/TX drops, pause frames)
ethtool -S eth0 | grep -iE 'crc|err|drop|miss|pause'

# 4. Capture L2 control protocols (STP BPDUs, LACP, LLDP) with Ethernet headers
tcpdump -i eth0 -e -nn -vv '(stp or ether proto 0x8809 or ether proto 0x88cc)'
```

## Drill 1: Broadcast Storm and MAC Flapping

An unmanaged loop—such as a user patching two wall jacks together or a switch with STP disabled—causes broadcast frames to multiply until CPU and link bandwidth hit 100%, while source MAC addresses bounce rapidly between ports.

### Fault Injection

Create two Linux bridges wired in a loop with `stp_state 0` (STP disabled) and inject a single ARP broadcast:

```bash
#!/usr/bin/env bash
set -euo pipefail

ip netns add storm-lab
ip netns exec storm-lab bash -c '
  ip link add br1 type bridge stp_state 0
  ip link add br2 type bridge stp_state 0
  ip link add p1a type veth peer name p1b
  ip link add p2a type veth peer name p2b

  ip link set p1a master br1 && ip link set p2a master br1
  ip link set p1b master br2 && ip link set p2b master br2
  for i in br1 br2 p1a p1b p2a p2b; do ip link set "$i" up; done

  # Add a host interface to br1 and send a single broadcast ARP
  ip link add h1 type veth peer name h1-br
  ip link set h1-br master br1
  ip link set h1 up && ip link set h1-br up
  ip addr add 10.99.0.1/24 dev h1
  arping -c 1 -I h1 10.99.0.254 &
'
sleep 2
```

### Verification and Recovery

Observe packet rates and MAC table thrashing:

```bash
ip netns exec storm-lab ip -s link show p1a
ip netns exec storm-lab timeout 2 bridge monitor fdb
```

The `TX` and `RX` packet counters on `p1a` and `p1b` will climb into hundreds of thousands of packets per second from a single `arping`, and `bridge monitor fdb` will show `h1`'s MAC address alternating between `p1a` and `p2a`.

Enable STP on `br1` (`ip -n storm-lab link set br1 type bridge stp_state 1`) or shut down one redundant link (`ip -n storm-lab link set p2a down`) to break the loop immediately, then delete the namespace (`ip netns del storm-lab`). In production, configure **storm-control** (e.g., `storm-control broadcast level 5.00`) and **BPDU Guard** on all access ports.

## Drill 2: Native VLAN Mismatch and Asymmetric Tagging

When one side of a trunk sends untagged frames for native VLAN `10` and the peer treats untagged frames as VLAN `20`, traffic silently leaks between isolated broadcast domains—or breaks completely when return traffic arrives tagged.

### Fault Injection

Configure a VLAN-aware Linux bridge trunk where `sw1` uses PVID `10` (untagged) and `sw2` uses PVID `20` (untagged):

```bash
#!/usr/bin/env bash
set -euo pipefail

ip netns add vsw1
ip netns add vsw2
ip link add t1 netns vsw1 type veth peer name t2 netns vsw2

for ns in vsw1 vsw2; do
  ip -n "$ns" link add br0 type bridge vlan_filtering 1
  ip -n "$ns" link set br0 up
done

ip -n vsw1 link set t1 master br0 && ip -n vsw1 link set t1 up
ip -n vsw2 link set t2 master br0 && ip -n vsw2 link set t2 up

# Mismatched native VLANs (PVID 10 vs PVID 20)
bridge -n vsw1 vlan add dev t1 vid 10 pvid untagged
bridge -n vsw1 vlan add dev t1 vid 20
bridge -n vsw2 vlan add dev t2 vid 20 pvid untagged
bridge -n vsw2 vlan add dev t2 vid 10

bridge -n vsw1 vlan show
bridge -n vsw2 vlan show
```

### Verification and Recovery

In `bridge vlan show`, `t1` displays `10 PVID Egress Untagged` while `t2` displays `20 PVID Egress Untagged`. Packets transmitted untagged from VLAN 10 on `vsw1` are classified into VLAN 20 on `vsw2`.

> [!WARNING]
> Always verify native VLAN consistency with LLDP (`lldpctl` / `show lldp neighbors detail`) and disable DTP/auto-trunking. Better yet, tag **all** VLANs on inter-switch trunks (`vlan_filtering 1` with no untagged PVID, or a dedicated unused blackhole native VLAN such as `999`).

Clean up with `ip netns del vsw1 && ip netns del vsw2`.

## Drill 3: LACP Partial-Member Blackhole

A physical fiber fault or ACL mismatch that drops data frames on one member of a 2-link LACP bundle while leaving LACPDU control frames intact creates a partial outage: roughly 50% of flows succeed and 50% hang.

### Fault Injection

Using `tc netem`, inject 100% packet loss for IPv4 data traffic on one member of an LACP bond while allowing LACP (`0x8809`) to pass, or drop all traffic on one `veth` peer after LACP converges:

```bash
# Attach a flower filter on member b1 to drop IPv4 packets (0x0800) while passing LACP (0x8809)
ip netns exec swB tc qdisc add dev b1 ingress
ip netns exec swB tc filter add dev b1 ingress protocol ip matchall action drop
```

### Verification

- `cat /proc/net/bonding/bond0` still reports `MII Status: up` for both `a0` and `a1` because `0x8809` LACPDUs are unaffected.
- Testing with varying L4 destination ports (`nc -z -w1 10.10.0.2 8001` vs `8002`) reveals deterministic failures on ports hashing to `a1` and instant connections on ports hashing to `a0`.
- `tcpdump -i a1 -nn` shows outbound SYNs leaving `a1` with zero inbound SYN-ACKs.

## Drill 4: Unidirectional Link and BPDU Starvation

If an STP-blocking port stops receiving BPDUs due to a one-way fiber break, the switch promotes the port to Forwarding once `Max Age` expires, creating a loop.

### Fault Injection and Verification

Simulate one-way BPDU loss on an Alternate/Blocking port `eth32` using `tc`:

```bash
# Drop inbound STP BPDUs (dst MAC 01:80:c2:00:00:00) on eth32
ip netns exec sw3 tc qdisc add dev eth32 ingress
ip netns exec sw3 tc filter add dev eth32 ingress protocol all \
  u32 match ether dst 01:80:c2:00:00:00 action drop
```

Watch `bridge -n sw3 -d link show`: after `Max Age` (`20s` in 802.1D, `6s` in RSTP), `eth32` transitions from `blocking` to `forwarding` despite `eth31` still being the active Root Port. On switches with **Loop Guard** enabled, the port instead enters `loop-inconsistent` (`blocking`) and logs a critical syslog alert, preventing the loop.

## Drill 5: MTU Mismatch Across Trunk Links

An L2 link configured with standard `1500`-byte MTU connecting two `9000`-byte jumbo-frame switches passes ARP, ping, SSH, and BGP keepalives without error, but stalls bulk TCP transfers (e.g., iSCSI, NFS, or VXLAN encapsulated packets) because Layer 2 switches do not fragment oversized Ethernet frames or send ICMP `Fragmentation Needed` messages.

Verify end-to-end L2 MTU before putting any trunk into service:

```bash
# Test 9000-byte jumbo frame end-to-end (8972 payload + 20 IP + 8 ICMP = 9000)
ping -M do -s 8972 -c 5 10.10.0.2
```

If `ping -s 1472` succeeds while `ping -s 8972` silently times out (with no ICMP `Frag Needed` reply), inspect `ip link show` and switch interface MTUs across every hop in the L2 path.
