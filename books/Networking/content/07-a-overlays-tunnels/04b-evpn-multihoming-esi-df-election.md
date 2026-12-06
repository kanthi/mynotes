---
title: 'EVPN Multihoming: Ethernet Segments, DF Election, Split Horizon and Aliasing'
---

# EVPN Multihoming: Ethernet Segments, DF Election, Split Horizon and Aliasing

Dual-homing a server or downstream switch to two leaf VTEPs for redundancy historically required proprietary **MC-LAG** (MLAG, vPC, ICCP) protocols and a dedicated inter-switch peer link to synchronize MAC tables and loop prevention. **EVPN All-Active Multihoming** ([RFC 7432](https://datatracker.ietf.org/doc/html/rfc7432), [RFC 8584](https://datatracker.ietf.org/doc/html/rfc8584)) eliminates proprietary peer-links entirely: both leaves participate in a shared **Ethernet Segment** coordinated purely through MP-BGP EVPN routes.

![EVPN Active-Active Multihoming: ESI, Type-1/4 Routes & DF Election](../../images/diagram-evpn-esi-df-election.svg)

## Ethernet Segment Identifiers (ESI)

An **Ethernet Segment (ES)** is the logical bundle of links connecting a multihomed host or switch to two or more VTEPs. Each ES is identified globally by a 10-byte **Ethernet Segment Identifier (ESI)**:

```text
+------------+-----------------------------------------------+
| Type (1 B) |                Value (9 bytes)                |
+------------+-----------------------------------------------+
```

Common ESI types used in production:

- **Type 0 (`0x00`)**: Manually configured 9-byte value (e.g., `03:44:38:39:ff:ff:01:00:01`). Explicit and deterministic across automation templates.
- **Type 1 (`0x01`)**: Auto-derived from LACP System MAC + Port Key.
- **Type 3 (`0x03`)**: Auto-derived from the local system MAC + a 3-byte local discriminator.

For **All-Active** multihoming, the downstream host runs a standard **802.3ad LACP** bond across Leaf-1 and Leaf-2. Both leaves must present the **same LACP System MAC and System Priority** on the bond members so the host believes it is talking to a single logical switch.

## Type-4 Routes and Designated Forwarder (DF) Election

Without coordination, a BUM frame arriving from a remote VTEP (Leaf-3) via ingress replication would reach *both* Leaf-1 and Leaf-2, causing both leaves to forward duplicate copies down the LACP bond to the host.

EVPN prevents BUM duplication with **Type-4 (Ethernet Segment)** routes and **DF Election**:

1. **ES Discovery**: Leaf-1 and Leaf-2 each originate a **Type-4** route carrying the 10-byte ESI and their VTEP IP, tagged with the `ES-Import Route Target` extended community derived from the ESI.
2. **Candidate List**: Both leaves import each other's Type-4 route, forming an identical ordered list of $N$ VTEPs attached to that ESI.
3. **DF Election**: For each VNI (or VLAN), exactly one VTEP is elected **Designated Forwarder (DF)** to forward BUM traffic *to* the local Ethernet Segment. The non-DF VTEP drops BUM traffic destined for that ESI. Unicast traffic is still forwarded by *both* leaves (All-Active).

### DF Election Algorithms

| Algorithm | Formula / Behavior | Churn on Link Failure |
| :--- | :--- | :--- |
| **Modulo** (RFC 7432 default) | `VNI mod N` index into sorted VTEP IP list | High: changing $N$ re-hashes nearly all VNIs |
| **HRW (Highest Random Weight)** (RFC 8584) | Scores each `(VTEP_IP, VNI)` pair; highest hash wins | Minimal: only VNIs on the failed VTEP move |
| **Preference-based** (RFC 8584) | Static admin preference per VTEP/ESI + tie-breaker | Deterministic: operator pins primary DF |

> [!TIP]
> Always prefer **HRW** (`evpn mh` / `df-preference` or `hrw`) in fabrics with hundreds of VNIs. Modulo DF election causes massive unnecessary BUM re-convergence across unrelated VNIs whenever a single leaf reloads.

## Type-1 Ethernet Auto-Discovery Routes: Aliasing and Mass Withdrawal

EVPN uses **Type-1 Ethernet Auto-Discovery (AD)** routes in two distinct scopes:

### 1. Type-1 Per-EVI (Aliasing and Backup Path)

When a host sends traffic up only one leg of its LACP bond (for example, hashing onto Leaf-1), only Leaf-1 learns the host's MAC and originates a Type-2 route. Remote Leaf-3 would normally send all return traffic to Leaf-1 alone, wasting half the available uplink bandwidth.

**Aliasing** solves this: both Leaf-1 and Leaf-2 advertise a **Type-1 per-EVI** route for the `(ESI, VNI)` pair. When Leaf-3 receives Leaf-1's Type-2 route (tagged with the non-zero ESI), it matches that ESI against the Type-1 per-EVI routes from *both* Leaf-1 and Leaf-2 and installs an **ECMP next-hop** across both VTEPs.

### 2. Type-1 Per-ES (Fast Mass Withdrawal)

If the bond link on Leaf-1 fails and the ES hosts 5,000 MAC addresses, withdrawing 5,000 individual Type-2 routes would cause slow convergence. Instead, Leaf-1 withdraws its single **Type-1 per-ES** route (containing the ESI and `MAX-ET` `0xffffffff`). Remote VTEPs immediately remove Leaf-1 from the ECMP group for every MAC associated with that ESI in $O(1)$ BGP messages.

## Split-Horizon Filtering in VXLAN

When the host sends a broadcast (ARP) or multicast frame up its LACP bond, hashing may send it to Leaf-1. Leaf-1 replicates the BUM frame to all Type-3 IMET peers—including Leaf-2. If Leaf-2 were the DF for that ESI, Leaf-2 would forward the frame *back down* the LACP bond to the originating host, creating a loop.

**Split-Horizon** prevents this:

- **In MPLS EVPN**: Leaf-1 pushes an **ESI Label** (advertised in its Type-1 per-ES route) onto BUM packets; Leaf-2 sees the matching ESI label and drops any packet destined for that local ESI.
- **In VXLAN EVPN (RFC 8365 Local-Bias)**: VXLAN has no extra label field in its 8-byte header. Instead, Leaf-2 inspects the **outer source IP** of incoming VXLAN BUM packets. Because Leaf-2 knows from Type-4 routes that `10.0.0.1` (Leaf-1) is a peer on the same ESI, Leaf-2 applies **local-bias filtering** and suppresses forwarding that packet back out the shared ES port—while still forwarding it to any *other* local single-homed ports in the same VNI.

## Linux + FRRouting EVPN Multihoming Configuration

Linux 5.10+ and FRRouting (`frr` 8.x/10.x) support native EVPN-MH without proprietary MLAG daemons. Configure the bond with a shared LACP system MAC and assign the ESI in `vtysh`:

```bash
# On both Leaf-1 and Leaf-2: create LACP bond with identical system MAC
ip link add bond-srv1 type bond mode 802.3ad \
  lacp_rate fast \
  xmit_hash_policy layer3+4 \
  ad_actor_system 44:38:39:ff:00:01

ip link set swp1 master bond-srv1
ip link set bond-srv1 master br10010
ip link set bond-srv1 up
```

Configure the ESI and EVPN-MH uplink tracking in `/etc/frr/frr.conf`:

```text
interface bond-srv1
 evpn mh es-id 03:44:38:39:ff:00:01:00:00:01
 evpn mh es-df-pref 50000
!
interface eth0
 evpn mh uplink
!
router bgp 65101
 address-family l2vpn evpn
  advertise-all-vni
 exit-address-family
```

Inspect ES peers, DF state, and aliasing in `vtysh`:

```bash
sudo vtysh -c "show evpn es"
sudo vtysh -c "show evpn es-evi"
sudo vtysh -c "show evpn next-hops vni 10010"
```

## Failure Modes

- **LACP `ad_actor_system` mismatch**: If Leaf-1 and Leaf-2 advertise different LACP system IDs, the host puts one leg into `standby`/`suspended` or drops the bond entirely, silently degrading All-Active to single-path or total outage. Verify `cat /proc/net/bonding/bond-srv1` on the server shows a single Aggregator ID across both NICs.
- **ESI mismatch between leaves**: If Leaf-1 uses ESI `...01` and Leaf-2 uses `...02` for the same host bond, Type-4 discovery fails, **both** leaves become DF, and the host receives duplicate BUM packets while local-bias split-horizon breaks.
- **Asymmetric uplink isolation (orphan/blackhole)**: If Leaf-1 loses all spine uplinks (`evpn mh uplink` down) while `bond-srv1` stays up, the host continues hashing 50% of outbound traffic to Leaf-1 where it blackholes. Enable **uplink failure detection** (`evpn mh uplink` / LACP suspend on uplink loss) so Leaf-1 brings `bond-srv1` down or suspends LACP immediately when isolated from the underlay.
- **Missing Type-1 per-EVI routes**: If `Type-1` per-EVI is disabled or filtered, remote VTEPs cannot perform Aliasing; return traffic pins to whichever leaf happened to originate the Type-2 MAC route, halving ingress bandwidth.
