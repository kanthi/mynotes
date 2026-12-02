---
title: 'BGP/MPLS IP VPNs: VRFs, Route Distinguishers and Route Targets'
---

# BGP/MPLS IP VPNs: VRFs, Route Distinguishers and Route Targets


![BGP/MPLS L3VPN Control Plane and 2-Label Data Plane](../../images/diagram-bgp-mpls-l3vpn-labels.svg)

## Learning goals

- Distinguish the distinct roles of Provider Edge (PE), Provider (P), and Customer Edge (CE) devices in an RFC 4364 network.
- Explain the precise structural and functional differences between Route Distinguishers (RDs) and Route Targets (RTs).
- Describe the encoding and structure of the VPN-IPv4 Address Family (AFI 1, SAFI 128) and MP-BGP update attributes.
- Analyze the two-label stack mechanism (Transport Label and VPN Label) during end-to-end data plane forwarding.
- Construct and evaluate L3VPN topology policies including Full Mesh, Hub-and-Spoke, and Extranet/Shared Services using Route Target export and import rules.
- Identify the role of BGP Route Reflectors, ADD-PATH, and RT-Constrain (RFC 4684) in scaling the L3VPN control plane.
- Map L3VPN concepts to EVPN Type-5 (RFC 9136) IP-prefix routes in VXLAN fabrics.

## Version note

The control plane simulation and encoding tests presented in this chapter were run in an unprivileged Linux execution environment with the following environment details:

- Kernel: Linux 6.12.94
- System utilities: iproute2 6.15.0
- Runtime: Python 3.13.5
- Execution context: an ordinary unprivileged user. The model is pure Python (standard library only), so it needs no namespaces, no root and no installs.

What was NOT run:
- The kernel data plane. This box's kernel is built without `CONFIG_NET_VRF`, so Linux VRF devices cannot be created, and loading the MPLS modules (`mpls_router`, `mpls_iptunnel`) needs root. The Linux and FRR configuration later in the chapter is written from the docs.
- FRRouting or any vendor NOS. The control plane is shown with a small model that implements the RFC 4364 rules the chapter is about (RD uniqueness, RT import/export, route-reflector best path per NLRI) and the real wire encodings of RDs, route targets and VPN-IPv4 NLRI. It is not a BGP implementation.

## Core concepts

BGP/MPLS IP VPNs (RFC 4364) allow a service provider network to transport overlapping IPv4 address spaces for multiple independent customers across a shared packet-switched backbone. The architecture completely hides customer routing state from the core of the network, requiring state only on the edge routers that interface directly with customer sites.

```text
  +----------+                                                     +----------+
  |  CE-Red1 |                                                     |  CE-Red2 |
  +----+-----+                                                     +-----+----+
       | (site 1)                                                        | (site 2)
  +----+-----------------------------------------------------------------+----+
  |  PE1                                                                 PE2  |
  |  [VRF RED] -- (VPN-IPv4: 65000:101:10.1.0.0/16) ---> [VRF RED]            |
  |  [VRF BLUE]                                          [VRF BLUE]           |
  +----+-----------------------------------------------------------------+----+
       | (Attachment Circuit)                                            |
  +----+-----+                                                     +-----+----+
  | CE-Blue1 |                                                     | CE-Blue2 |
  +----------+                                                     +----------+
```

### Architectural roles: PE, P, and CE

The RFC 4364 network is segmented into three functional device roles:

| Role | Name | Functions & State Requirements |
| :--- | :--- | :--- |
| **CE** | Customer Edge | Customer premise router or switch. Interacts with PE via standard IP routing (static, eBGP, OSPF). Unaware of MPLS, VRFs, RDs, or RTs. |
| **PE** | Provider Edge | Maintains Virtual Routing and Forwarding (VRF) instances per customer. Performs MP-BGP route distribution, maps customer IPv4 routes to VPN-IPv4 routes, attaches MPLS VPN labels, and pushes transport MPLS labels. |
| **P** | Provider | Core backbone router. Runs standard IGP (OSPF/IS-IS) and MPLS label distribution (LDP or SR-MPLS). Holds **zero customer routes** and zero VRF state. Forwards packets strictly based on the top MPLS transport label. |

Because P routers do not maintain customer routing state, the provider core can scale to tens of thousands of customer sites without experiencing memory or processing exhaustion on transit nodes.

### Virtual Routing and Forwarding (VRF)

A VRF is a virtual router instance inside a PE. Each VRF maintains an independent:
1. Routing table (RIB) and Forwarding table (FIB).
2. Set of associated interfaces (Attachment Circuits).
3. Routing protocol process instances (e.g., per-VRF eBGP or OSPF).
4. Set of import/export policies defined by Route Targets.

VRFs isolate customer traffic at the edge. A site assigned to VRF `RED` cannot reach or observe routes in VRF `BLUE` unless explicit route leaking policy is applied.

### Route Distinguishers (RD): Achieving uniqueness

When multiple customers use RFC 1918 private IPv4 space (e.g., both Customer RED and Customer BLUE use `10.1.0.0/16`), a provider cannot transport these prefixes across BGP without causing route collisions.

The **Route Distinguisher (RD)** is an 8-octet structure prepended to a 4-octet IPv4 prefix to form a 12-octet **VPN-IPv4 address**. Its sole purpose is to make prefixes globally unique within MP-BGP.

> [!IMPORTANT]
> The RD has **no policy meaning**. It does not decide which VRF imports a route. It exists only to keep VPN-IPv4 routes unique in BGP.

Per RFC 4364 Section 4.2, an RD consists of a 2-octet Type field followed by a 6-octet Value field:

```text
+-------------------+-----------------------------------+
| Type (2 Octets)   | Value (6 Octets)                  |
+-------------------+-----------------------------------+
| Type 0 (0x0000)   | 2-octet ASN : 4-octet integer     |
| Type 1 (0x0001)   | 4-octet IPv4 address : 2-octet int|
| Type 2 (0x0002)   | 4-octet ASN : 2-octet integer     |
+-------------------+-----------------------------------+
```

### Route Targets (RT): Defining topology policy

While the RD makes routes unique, the **Route Target (RT)** determines route distribution and policy. An RT is a BGP Extended Community (RFC 4360) encoded as an 8-octet value:
- Type: `0x00` (2-octet AS-specific), `0x01` (IPv4-address-specific) or `0x02` (4-octet AS-specific). Set the high bit (`0x40`) and the community becomes non-transitive; route targets are transitive.
- Sub-type: `0x02` (Route Target).

When a PE redistributes a route from a VRF into MP-BGP, it attaches one or more **Export RTs**. When a remote PE receives a VPN-IPv4 route, it inspects the attached RTs against the **Import RTs** configured on its local VRFs. If a matching RT exists, the route is installed into that VRF's RIB.

```text
[PE1 VRF RED]
  Export RT: 65000:100 --(MP-BGP Update)--> [PE2 VRF RED]
                                              Import RT: 65000:100 (MATCH -> Import prefix)
                                            [PE2 VRF BLUE]
                                              Import RT: 65000:200 (NO MATCH -> Ignore)
```

### VPN-IPv4 address family and MP-BGP

Standard BGP-4 carries IPv4 unicast prefixes (AFI 1, SAFI 1). To transport VPN-IPv4 routes, Multiprotocol BGP (MP-BGP, RFC 4760) defines:
- **AFI 1** (IPv4)
- **SAFI 128** (MPLS-labeled VPN-IPv4)

Routes are carried in the `MP_REACH_NLRI` attribute. Each NLRI entry encodes:
1. Prefix length in bits (24 bits of label + 64 bits of RD + IPv4 prefix length).
2. MPLS VPN label (20 bits label value, 3 bits TC, 1 bit Bottom-of-Stack `S=1`).
3. 8-octet Route Distinguisher.
4. IPv4 prefix bytes.

```text
+-------------------+---------------------+------------------+--------------------+
| Length (1 octet)  | VPN Label (3 octets)| RD (8 octets)    | IPv4 Prefix Bytes  |
| 24 + 64 + len     | 20-bit label, S=1   | Type + Value     | 1 to 4 octets      |
+-------------------+---------------------+------------------+--------------------+
```

### Data plane forwarding: The two-label stack

Data plane transit across an RFC 4364 backbone uses a two-label MPLS stack:

1. **Outer / Transport Label (Top of Stack)**: Assigned by LDP or Segment Routing (SR-MPLS) in the P-router core. Directs the packet across the backbone to the egress PE's loopback address. P routers pop or swap this label.
2. **Inner / VPN Label (Bottom of Stack)**: Assigned by the egress PE via MP-BGP. Identifies the specific destination VRF or interface/prefix on the egress PE.

```text
[CE-Red1] --(IP Packet)--> [PE1] --(Push Stack: [Transport | VPN])--> [P1] --(Swap Transport)--> [P2 (PHP: Pop Transport)] --(VPN Label)--> [PE2] --(Lookup VPN Label & Forward IP)--> [CE-Red2]
```

At the final P router before the egress PE, Penultimate Hop Popping (PHP) typically removes the outer transport label. The egress PE receives the packet containing only the inner VPN label, performs a lookup in its local label forwarding table, strips the VPN label, and forwards the bare IP packet out the appropriate VRF interface.

### Label allocation schemes

PE routers can allocate VPN labels using three models:

| Scheme | Description | Trade-offs |
| :--- | :--- | :--- |
| **Per-VRF** | One VPN label allocated for the entire VRF on that PE. | Minimizes label table size. Requires a second lookup (IP FIB) at the egress PE after stripping the label. |
| **Per-Prefix** | Unique VPN label for every prefix in the VRF. | High label consumption. Direct lookup to egress adjacency, bypassing IP FIB lookup on egress PE. |
| **Per-CE / Per-Interface** | One VPN label per customer attachment interface or next-hop CE. | Medium scale. Useful for hub-and-spoke or DMZ firewall routing patterns. |

### Scalability mechanisms: Route Reflectors, ADD-PATH, and RT-Constrain

In large networks, running a full mesh of iBGP MP-BGP sessions between all PE routers is unsustainable. **Route Reflectors (RRs)** are deployed to reflect VPN-IPv4 updates.

**Path hiding with shared RDs**
A BGP Route Reflector selects the single best path per NLRI key `(RD, Prefix)`. If two PEs advertise the same prefix (e.g., `10.1.0.0/16`) using the **same RD**, the RR selects only one best path and reflects that single route. The alternate path is hidden from the rest of the network, preventing multipath load balancing and fast reroute convergence.

> [!TIP]
> Assign a **unique RD per VRF per PE**, for example type 1 `router-id:vrf-number`. The same customer prefix exported by two PEs then forms two distinct VPN-IPv4 NLRIs, and a route reflector reflects both paths. ADD-PATH (RFC 7911) on the reflector is the other fix, but it has to be supported and enabled on every PE and RR.

**RT-Constrain (RFC 4684)**
Without RFC 4684, an RR reflects every VPN-IPv4 route to every PE. PEs then discard routes that do not match any local Import RT. In a network with 1,000 PEs, this creates massive memory and processing overhead.

**RT-Constrain (AFI 1, SAFI 132)** allows PEs to advertise their configured Import RTs to the RR using BGP updates. The RR builds an RT subscription table and forwards VPN-IPv4 routes *only* to PEs that have explicitly subscribed to those RTs.

### PE-CE routing protocols

PE and CE routers exchange routes using standard protocols:
- **Static routing**: Simple, low overhead; managed manually per VRF.
- **eBGP**: Standard choice for multi-homed enterprise sites.
  - *AS-override*: If distinct customer sites use the same BGP Autonomous System Number (e.g., AS 65001), PE overrides the customer AS in the `AS_PATH` with the provider AS so the remote CE does not drop the route due to loop prevention.
  - *Allowas-in*: Configured on the CE to permit receiving its own AS in the path up to a specified threshold.
- **OSPF**: When customer sites use OSPF internally.
  - *Domain ID*: Carried as a BGP extended community to distinguish intra-area/inter-area routes from external routes across the BGP superbackbone.
  - *DN Bit / Route Tag*: Set in OSPF LSAs to prevent routing loops when a CE is multi-homed to two PEs.

### EVPN Type-5 comparison (RFC 9136)

In modern VXLAN network fabrics, Ethernet VPN (EVPN, AFI 25, SAFI 70) replaces or complements L3VPN for inter-subnet routing. EVPN **Type-5 (IP Prefix Route)** accomplishes the exact same functional goal as RFC 4364:
- Identifies IP prefixes with an RD and Route Targets.
- Maps IP prefixes to a Virtual Network Identifier (VNI) instead of an MPLS VPN label.
- Uses VXLAN encapsulations (IP/UDP/VXLAN header) over an IP underlay instead of a two-label MPLS stack over an LDP/SR underlay.

## The lab

The following Python script (`l3vpn.py`) implements a control-plane model of RFC 4364 BGP/MPLS IP VPNs. It provides bit-level binary encodings for Route Distinguishers, Route Targets, and MP_REACH VPN-IPv4 NLRIs, alongside a route reflector engine to demonstrate route selection, path hiding, and RT import/export policies.

```python
#!/usr/bin/env python3
"""l3vpn.py: a BGP/MPLS IP VPN (RFC 4364) control plane in miniature.

PEs hold VRFs (RD, import/export route targets), export customer routes as VPN-IPv4 routes
through a route reflector, and import them by route target. Stdlib only.
"""
import ipaddress, struct

def rd_bytes(rd):
    """'65000:1' -> type 0 (2-octet ASN : 4-octet number); '192.0.2.1:7' -> type 1 (RFC 4364 4.2)."""
    admin, num = rd.split(":")
    if "." in admin:
        return struct.pack("!H4sH", 1, ipaddress.IPv4Address(admin).packed, int(num))
    return struct.pack("!HHI", 0, int(admin), int(num))

def rt_bytes(rt):
    """Route Target, 2-octet-AS-specific extended community: type 0x00, sub-type 0x02 (RFC 4360)."""
    asn, num = rt.split(":")
    return struct.pack("!BBHI", 0x00, 0x02, int(asn), int(num))

def vpnv4_nlri(label, rd, prefix):
    """MP_REACH NLRI for SAFI 128: length in bits, 3-octet label (bottom-of-stack set), RD, prefix."""
    net = ipaddress.ip_network(prefix)
    pbytes = net.network_address.packed[:(net.prefixlen + 7) // 8]
    lab = (label << 4 | 1).to_bytes(3, "big")
    return bytes([24 + 64 + net.prefixlen]) + lab + rd_bytes(rd) + pbytes

class VRF:
    def __init__(self, name, rd, imp, exp, label):
        self.name, self.rd, self.imp, self.exp, self.label = name, rd, set(imp), set(exp), label
        self.local, self.table = {}, {}        # prefix -> CE ; prefix -> (next-hop PE, VPN label, origin)

class PE:
    def __init__(self, name, loopback, transport_label):
        self.name, self.lo, self.tlabel, self.vrfs = name, loopback, transport_label, {}
    def vrf(self, *a):
        v = VRF(*a); self.vrfs[v.name] = v; return v
    def export(self):
        for v in self.vrfs.values():
            for prefix in v.local:
                yield dict(rd=v.rd, prefix=prefix, rts=set(v.exp), nh=self.lo, label=v.label,
                           origin=f"{self.name}/{v.name}")
    def import_routes(self, routes):
        for v in self.vrfs.values():
            v.table = {p: (self.lo, None, f"{self.name}/{v.name} (connected)") for p in v.local}
            for r in routes:
                if r["origin"] == f"{self.name}/{v.name}" or not (r["rts"] & v.imp):
                    continue
                cand = (r["nh"], r["label"], r["origin"])
                if r["prefix"] in v.table:      # one prefix, two VPN routes: the VRF can hold only one
                    old = v.table[r["prefix"]]
                    print(f"   {self.name}/{v.name}: {r['prefix']} offered by {old[2]} and {cand[2]}; "
                          f"keeping {old[2]}")
                    continue
                v.table[r["prefix"]] = cand

def reflect(pes):
    """Route reflector: best path per NLRI key (RD, prefix); without ADD-PATH only one path survives."""
    best = {}
    for pe in pes:
        for r in pe.export():
            key = (r["rd"], r["prefix"])
            if key not in best or ipaddress.ip_address(r["nh"]) < ipaddress.ip_address(best[key]["nh"]):
                if key in best:
                    print(f"   RR: {key[0]}:{key[1]} from {r['origin']} and {best[key]['origin']} "
                          f"is ONE NLRI; keeping {r['origin']}")
                best[key] = r
            else:
                print(f"   RR: {key[0]}:{key[1]} from {r['origin']} and {best[key]['origin']} "
                      f"is ONE NLRI; keeping {best[key]['origin']}")
    return list(best.values())

def run(pes):
    routes = reflect(pes)
    for pe in pes:
        pe.import_routes(routes)

def dump(pe, vname):
    v = pe.vrfs[vname]
    print(f"   {pe.name} VRF {vname} (RD {v.rd}, import {sorted(v.imp)}):")
    for p, (nh, lab, origin) in sorted(v.table.items()):
        if lab is None:
            via = "local CE"
        elif nh == pe.lo:
            via = f"local VRF leak, label {lab}"      # same PE: no transport label needed
        else:
            via = f"via {nh} labels [{TRANSPORT[nh]}, {lab}]"
        print(f"      {p:<15} {via:<34} from {origin}")

TRANSPORT = {}

def build(red_rd2="65000:102", blue_rd2="65000:202", red_imp_extra=()):
    pe1, pe2, pe3 = PE("PE1", "10.255.0.1", 16001), PE("PE2", "10.255.0.2", 16002), PE("PE3", "10.255.0.3", 16003)
    for pe in (pe1, pe2, pe3):
        TRANSPORT[pe.lo] = pe.tlabel                  # label the core uses to reach that PE (LDP/SR)
    pe1.vrf("RED", "65000:101", ["65000:100"], ["65000:100"], 24001).local["10.1.0.0/16"] = "red-hq"
    pe2.vrf("RED", red_rd2, ["65000:100", *red_imp_extra], ["65000:100"], 24002).local["10.2.0.0/16"] = "red-branch"
    pe1.vrf("BLUE", "65000:201", ["65000:200"], ["65000:200"], 24011).local["10.1.0.0/16"] = "blue-hq"
    pe3.vrf("BLUE", blue_rd2, ["65000:200"], ["65000:200"], 24013).local["10.3.0.0/16"] = "blue-branch"
    return pe1, pe2, pe3

if __name__ == "__main__":
    print("== 1. two customers, both using 10.1.0.0/16, unique RDs")
    pe1, pe2, pe3 = build()
    run([pe1, pe2, pe3])
    dump(pe2, "RED"); dump(pe3, "BLUE")
    r = next(x for x in pe1.export() if x["origin"] == "PE1/RED")
    print(f"   VPN-IPv4 NLRI for {r['rd']}:{r['prefix']} label {r['label']}: {vpnv4_nlri(r['label'], r['rd'], r['prefix']).hex(' ')}")
    print(f"   route target 65000:100 as an extended community:  {rt_bytes('65000:100').hex(' ')}")

    print("== 2. RD reused across sites of different customers (RED on PE2 and BLUE on PE3 both use 65000:9)")
    pe1, pe2, pe3 = build(red_rd2="65000:9", blue_rd2="65000:9")
    pe2.vrfs["RED"].local["10.9.0.0/16"] = "red-lab"; pe3.vrfs["BLUE"].local["10.9.0.0/16"] = "blue-lab"
    run([pe1, pe2, pe3])
    dump(pe1, "RED"); dump(pe1, "BLUE")

    print("== 3. one wrong import RT: RED on PE2 also imports 65000:200 (BLUE's export)")
    pe1, pe2, pe3 = build(red_imp_extra=["65000:200"])
    run([pe1, pe2, pe3])
    dump(pe2, "RED")

    print("== 4. hub and spoke: spokes export 65000:301 / import 65000:302, the hub does the reverse")
    TRANSPORT.clear()
    h, s1, s2 = PE("PE-H", "10.255.0.10", 16010), PE("PE-S1", "10.255.0.11", 16011), PE("PE-S2", "10.255.0.12", 16012)
    for pe in (h, s1, s2):
        TRANSPORT[pe.lo] = pe.tlabel
    h.vrf("GREEN", "65000:310", ["65000:301"], ["65000:302"], 24100).local["0.0.0.0/0"] = "hub-firewall"
    s1.vrf("GREEN", "65000:311", ["65000:302"], ["65000:301"], 24101).local["10.11.0.0/16"] = "shop-1"
    s2.vrf("GREEN", "65000:312", ["65000:302"], ["65000:301"], 24102).local["10.12.0.0/16"] = "shop-2"
    run([h, s1, s2])
    dump(s1, "GREEN"); dump(h, "GREEN")

    print("== 5. extranet: a shared-services VRF imports both customers")
    TRANSPORT.clear()
    pe1, pe2, pe3 = build()
    svc = pe3.vrf("SVC", "65000:901", ["65000:100", "65000:200"], ["65000:999"], 24900)
    svc.local["10.99.0.0/24"] = "dns-ntp"
    for pe, name in ((pe1, "RED"), (pe2, "RED"), (pe1, "BLUE"), (pe3, "BLUE")):
        pe.vrfs[name].imp.add("65000:999")
    run([pe1, pe2, pe3])
    dump(pe3, "SVC"); dump(pe2, "RED")
```

To execute the lab script and capture its precise control plane output:

```bash
python3 l3vpn.py
```

```text
== 1. two customers, both using 10.1.0.0/16, unique RDs
   PE2 VRF RED (RD 65000:102, import ['65000:100']):
      10.1.0.0/16     via 10.255.0.1 labels [16001, 24001] from PE1/RED
      10.2.0.0/16     local CE                           from PE2/RED (connected)
   PE3 VRF BLUE (RD 65000:202, import ['65000:200']):
      10.1.0.0/16     via 10.255.0.1 labels [16001, 24011] from PE1/BLUE
      10.3.0.0/16     local CE                           from PE3/BLUE (connected)
   VPN-IPv4 NLRI for 65000:101:10.1.0.0/16 label 24001: 68 05 dc 11 00 00 fd e8 00 00 00 65 0a 01
   route target 65000:100 as an extended community:  00 02 fd e8 00 00 00 64
```

```text
== 2. RD reused across sites of different customers (RED on PE2 and BLUE on PE3 both use 65000:9)
   RR: 65000:9:10.9.0.0/16 from PE3/BLUE and PE2/RED is ONE NLRI; keeping PE2/RED
   PE1 VRF RED (RD 65000:101, import ['65000:100']):
      10.1.0.0/16     local CE                           from PE1/RED (connected)
      10.2.0.0/16     via 10.255.0.2 labels [16002, 24002] from PE2/RED
      10.9.0.0/16     via 10.255.0.2 labels [16002, 24002] from PE2/RED
   PE1 VRF BLUE (RD 65000:201, import ['65000:200']):
      10.1.0.0/16     local CE                           from PE1/BLUE (connected)
      10.3.0.0/16     via 10.255.0.3 labels [16003, 24013] from PE3/BLUE
```

```text
== 3. one wrong import RT: RED on PE2 also imports 65000:200 (BLUE's export)
   PE2/RED: 10.1.0.0/16 offered by PE1/RED and PE1/BLUE; keeping PE1/RED
   PE2 VRF RED (RD 65000:102, import ['65000:100', '65000:200']):
      10.1.0.0/16     via 10.255.0.1 labels [16001, 24001] from PE1/RED
      10.2.0.0/16     local CE                           from PE2/RED (connected)
      10.3.0.0/16     via 10.255.0.3 labels [16003, 24013] from PE3/BLUE
```

```text
== 4. hub and spoke: spokes export 65000:301 / import 65000:302, the hub does the reverse
   PE-S1 VRF GREEN (RD 65000:311, import ['65000:302']):
      0.0.0.0/0       via 10.255.0.10 labels [16010, 24100] from PE-H/GREEN
      10.11.0.0/16    local CE                           from PE-S1/GREEN (connected)
   PE-H VRF GREEN (RD 65000:310, import ['65000:301']):
      0.0.0.0/0       local CE                           from PE-H/GREEN (connected)
      10.11.0.0/16    via 10.255.0.11 labels [16011, 24101] from PE-S1/GREEN
      10.12.0.0/16    via 10.255.0.12 labels [16012, 24102] from PE-S2/GREEN
```

```text
== 5. extranet: a shared-services VRF imports both customers
   PE3/SVC: 10.1.0.0/16 offered by PE1/RED and PE1/BLUE; keeping PE1/RED
   PE3 VRF SVC (RD 65000:901, import ['65000:100', '65000:200']):
      10.1.0.0/16     via 10.255.0.1 labels [16001, 24001] from PE1/RED
      10.2.0.0/16     via 10.255.0.2 labels [16002, 24002] from PE2/RED
      10.3.0.0/16     local VRF leak, label 24013        from PE3/BLUE
      10.99.0.0/24    local CE                           from PE3/SVC (connected)
   PE2 VRF RED (RD 65000:102, import ['65000:100', '65000:999']):
      10.1.0.0/16     via 10.255.0.1 labels [16001, 24001] from PE1/RED
      10.2.0.0/16     local CE                           from PE2/RED (connected)
      10.99.0.0/24    via 10.255.0.3 labels [16003, 24900] from PE3/SVC
```

## Reading the results

### Scenario 1: Basic two-customer isolation and byte encodings
In scenario 1, two customers (`RED` and `BLUE`) both use `10.1.0.0/16`.
- `PE2` imports `10.1.0.0/16` into VRF `RED` via next-hop `10.255.0.1` using transport label `16001` and VPN label `24001` originated by `PE1/RED`.
- `PE3` imports `10.1.0.0/16` into VRF `BLUE` via next-hop `10.255.0.1` using transport label `16001` and VPN label `24011` originated by `PE1/BLUE`.
- Same prefix, same next-hop PE, different VPN label. The VPN label is what tells `PE1` which VRF an arriving packet belongs to. The transport labels (`16001` to reach `PE1`, and so on) are fixed values in the model standing in for whatever LDP or SR would have distributed; the P routers only ever look at that outer label.

**Binary NLRI breakdown**
The output reveals the exact byte encoding for VPN-IPv4 prefix `65000:101:10.1.0.0/16` with VPN label `24001`:
`68 05 dc 11 00 00 fd e8 00 00 00 65 0a 01`

- `68`: Length field in bits (`0x68` = 104 bits: 24 label bits + 64 RD bits + 16 IP prefix bits).
- `05 dc 11`: 3-octet MPLS VPN label field.
  - The label is the top 20 bits: `24001` is `0x5DC1`. Shifted left by four bits it becomes `0x5DC10`.
  - The low nibble holds the 3 TC bits (`000`) and the bottom-of-stack bit (`1`), so the field is `0x5DC10 | 1 = 0x05DC11`.
- `00 00 fd e8 00 00 00 65`: 8-octet Type 0 Route Distinguisher (`65000:101`).
  - `00 00`: Type 0 (2-octet ASN).
  - `fd e8`: ASN 65000 (`0xFDE8`).
  - `00 00 00 65`: Integer Value 101 (`0x00000065`).
- `0a 01`: IPv4 Prefix `10.1.0.0/16` (2 octets required for a `/16` prefix: `10` = `0x0A`, `1` = `0x01`).

**Binary Extended Community breakdown**
Route Target `65000:100` encodes as:
`00 02 fd e8 00 00 00 64`

- `00`: Type `0x00` (2-octet AS-specific extended community).
- `02`: Sub-type `0x02` (Route Target).
- `fd e8`: ASN 65000.
- `00 00 00 64`: Value 100 (`0x00000064`).

### Scenario 2: Path hiding via duplicate RDs
In scenario 2, `RED` on `PE2` and `BLUE` on `PE3` both assign the same RD (`65000:9`) to advertise local prefix `10.9.0.0/16`.
- The Route Reflector constructs the NLRI key `(65000:9, 10.9.0.0/16)`.
- Because both advertisements share the exact same key, the RR evaluates them as competing paths for a single NLRI.
- The RR keeps only `PE2/RED` and discards `PE3/BLUE`.
- As a result, `10.9.0.0/16` from `PE3/BLUE` completely disappears from `PE1`'s BLUE VRF table. This illustrates why RDs must be distinct per VRF across all PEs.

### Scenario 3: Accidental route leak via misconfigured import RT
In scenario 3, `PE2`'s `RED` VRF is misconfigured to import RT `65000:200` (Customer BLUE's export RT).
- `PE2` receives `10.3.0.0/16` from `PE3/BLUE` and installs it into VRF `RED`.
- For prefix `10.1.0.0/16`, `PE2` now has two candidates: `PE1/RED` and `PE1/BLUE`. The model keeps the first one it imported (`PE1/RED`) and prints the collision. Isolation is already broken for `10.3.0.0/16`, and RED's own `10.1.0.0/16` is one best-path decision away from pointing at BLUE's network.
- Note what did *not* help: RED and BLUE use different RDs everywhere. Different RDs keep the routes apart in BGP. They do nothing to stop a VRF importing them.

> [!NOTE]
> The model keeps the first imported route when two VPN routes for the same prefix land in one VRF. A real PE runs the normal BGP best-path selection (LOCAL_PREF, AS_PATH length, MED, and so on) among the imported candidates, so which customer "wins" depends on attributes you probably did not set on purpose.

### Scenario 4: Hub-and-Spoke topology
In scenario 4, a hub-and-spoke topology is constructed using asymmetrical RT design:
- Spokes (`PE-S1`, `PE-S2`) export `65000:301` and import `65000:302`.
- Hub (`PE-H`) imports `65000:301` and exports `65000:302`.
- `PE-S1` receives only the default route `0.0.0.0/0` from `PE-H`. It never sees `10.12.0.0/16` from `PE-S2`, so shop-1 to shop-2 traffic follows the default to the hub with labels `[16010, 24100]`.
- The hub PE learns both shops, so it can deliver the traffic. What the model hides is the return leg: if the hub CE (here a firewall) hands the packet back to the same VRF on `PE-H`, that VRF would forward it straight to the other spoke. That is fine. But if the hub VRF also exported the spokes' specific routes with RT `65000:302`, spokes would learn each other and bypass the firewall. Real designs therefore use two VRFs on the hub PE (often called hub-in and hub-out, with two interfaces or subinterfaces to the hub CE): one imports the spoke routes and faces the CE, the other exports only what the CE advertises back.

### Scenario 5: Shared-services extranet and address collision
In scenario 5, a services VRF (`SVC`) on `PE3` imports RTs from both `RED` (`65000:100`) and `BLUE` (`65000:200`).
- Both `RED` and `BLUE` export `10.1.0.0/16`.
- VRF `SVC` receives both offers. It keeps `PE1/RED`'s `10.1.0.0/16` and rejects `PE1/BLUE`'s offer.
- BLUE's site at `10.1.0.0/16` can still send to `10.99.0.0/24` (BLUE imports `65000:999`), but the replies follow the services VRF's only route for `10.1.0.0/16`, which points at RED's site. BLUE's `10.3.0.0/16` branch works because nobody else uses that range (it appears as a local VRF leak on `PE3`, with no transport label). Extranets need non-overlapping customer space, or NAT in front of the services VRF.

## Production configuration examples

*The following configurations are provided for reference and were not executed in the test environment (written from official documentation).*

### FRRouting (FRR) production configuration

Below is a complete FRR configuration for a PE router running MPLS-L3VPN with BGP control plane and Linux kernel VRF integration.

**Linux Kernel Interface & VRF Setup**

```bash
# Enable MPLS kernel modules and label processing
modprobe mpls_router
modprobe mpls_iptunnel
sysctl -w net.mpls.platform_labels=1048575
sysctl -w net.mpls.conf.eth0.input=1

# Create Linux VRF master devices and bind customer interfaces
ip link add RED type vrf table 101
ip link add BLUE type vrf table 102
ip link set dev RED up
ip link set dev BLUE up

ip link set dev eth1 master RED
ip link set dev eth2 master BLUE
ip link set dev eth1 up
ip link set dev eth2 up
```

**FRR `frr.conf` Configuration**

```text
router bgp 65000
 bgp router-id 10.255.0.2
 no bgp default ipv4-unicast
 !
 ! Core iBGP sessions to Route Reflectors carrying VPN-IPv4
 neighbor 10.255.0.254 remote-as 65000
 neighbor 10.255.0.254 update-source lo
 !
 address-family ipv4 vpn
  neighbor 10.255.0.254 activate
 exit-address-family
!
router bgp 65000 vrf RED
 bgp router-id 10.255.0.2
 !
 address-family ipv4 unicast
  rd vpn export 65000:102
  rt vpn both 65000:100
  label vpn export auto
  export vpn
  import vpn
  redistribute connected
 exit-address-family
!
router bgp 65000 vrf BLUE
 bgp router-id 10.255.0.2
 !
 address-family ipv4 unicast
  rd vpn export 65000:202
  rt vpn both 65000:200
  label vpn export auto
  export vpn
  import vpn
  redistribute connected
 exit-address-family
```

### Vendor-neutral operational verification commands

When troubleshooting L3VPN instances on production routers, use the following operational commands:

1. **Verify VPN-IPv4 Control Plane Table**:
   Inspect exported routes, attached Route Targets, and assigned VPN labels.
   ```text
   show bgp vpnv4 unicast all
   show bgp vpnv4 unicast rd 65000:101 10.1.0.0/16
   ```

2. **Verify VRF Routing Table (RIB)**:
   Ensure VPN-IPv4 routes imported successfully into the VRF instance.
   ```text
   show ip route vrf RED
   ```

3. **Verify MPLS Label Forwarding Information Base (LFIB)**:
   Confirm top transport label bindings and bottom VPN label bindings.
   ```text
   show mpls table
   show mpls forwarding-table
   ```

4. **Verify Data Plane Connectivity across VRF**:
   Execute ICMP checks sourced from the specific VRF context.
   ```text
   ping vrf RED 10.2.0.1
   traceroute vrf RED 10.2.0.1
   ```

## Gotchas

1. **Confusing RDs and RTs**: RDs do not control which VRF imports a route; they only establish globally unique address strings in BGP. RTs are policy attributes that dictate route leakage and importing.
2. **Reusing RDs across PEs**: identical RDs on multiple PEs make the same prefix one NLRI at the route reflector, which reflects only its best path. Within one customer that kills multipath and slows failover; across customers (lab scenario 2) a route vanishes. ADD-PATH on the RR mitigates the first case only if every PE supports it.
3. **Typo in Route Target configuration**: a wrong import RT either silently drops routes (the route sits in the VPN table but never reaches the VRF) or silently leaks another customer's routes in (lab scenario 3). Neither produces a log message. Review RT changes like firewall rules.
4. **Overlapping IP space in Extranets**: Importing multiple customer VRFs into a central shared services VRF causes prefix collisions if customers use identical IP addressing. Non-overlapping space or NAT must be enforced.
5. **Missing RT-Constrain (RFC 4684)**: Omitting RT-Constrain forces Route Reflectors to flood all VPN-IPv4 routes to every PE, exhausting memory and CPU on edge routers that do not hold matching VRFs.
6. **PE-CE eBGP routing loops (AS-Path rejection)**: When customer sites share an AS number, eBGP drops routes from remote sites due to `AS_PATH` loop prevention. `as-override` must be configured on the PE, or `allowas-in` on the CE.
7. **MTU and the label stack**: two labels add 8 bytes (4 per label), and TI-LFA or other tunnels can add more. MPLS routers generally do not fragment labelled packets, so a core link left at 1500 drops full-size customer packets. Size core MTU for 1500 plus the deepest label stack you will ever push, and test it with a DF ping from inside the VRF.
8. **Label Exhaustion from Per-Prefix Label Allocation**: Configuring `label allocation per-prefix` in large enterprise VRFs with thousands of routes can exhaust the hardware MPLS label space (LFIB). Use `label allocation per-vrf` where possible.

## Exercises

1. **Route Target Filtering Observation**:
   - Edit `l3vpn.py` to change `PE2`'s `RED` VRF import RT from `65000:100` to `65000:999`.
   - Execute the script and observe that `10.1.0.0/16` disappears from `PE2`'s `RED` table while remaining present in `PE1`'s local table.

2. **Extranet Route Export Isolation**:
   - Modify Scenario 5 in `l3vpn.py` so that `PE3`'s `SVC` VRF exports `65000:999` but Customer `BLUE` does not add `65000:999` to its import list.
   - Run the code and verify via output dumps that Customer `RED` can reach shared services (`10.99.0.0/24`) while Customer `BLUE` is completely isolated.

3. **Hexadecimal Encoding Calculation**:
   - Manually derive the hex string for a Type 1 RD (`192.0.2.1:7`).
   - Run `l3vpn.py` using Python interactive mode to call `rd_bytes("192.0.2.1:7").hex(' ')` and verify your calculation matches the output (`00 01 c0 00 02 01 00 07`).

4. **Hub-and-Spoke Traffic Path Verification**:
   - Inspect the scenario 4 output above.
   - Verify that spoke router `PE-S1` holds no direct route to `10.12.0.0/16` (Shop 2), and identify the exact label stack `[16010, 24100]` required to forward spoke-to-spoke traffic through the hub PE.

## Verification

- **Executed**:
  - Python control plane emulation (`l3vpn.py`) under Linux 6.12.94 / Python 3.13.5.
  - Bit-level verification of RFC 4364 RD Type 0/Type 1 binary structures.
  - Bit-level verification of RFC 4360 Route Target extended community encodings.
  - Bit-level verification of RFC 8277 / RFC 4364 24-bit MPLS label and VPN-IPv4 NLRI bit-length calculations.
  - Control plane evaluation of path hiding, hub-and-spoke asymmetric RTs, and extranet route collisions.

- **Not Executed**:
  - Hardware packet forwarding, Linux kernel MPLS routing (`mpls_iptunnel`), or interface VRF binding (`CONFIG_NET_VRF`).
  - Physical FRR daemon instantiation or vendor-specific router platform executions.

## Sources

- **RFC 4364**: BGP/MPLS IP Virtual Private Networks (VPNs). <https://datatracker.ietf.org/doc/html/rfc4364>
- **RFC 4360**: BGP Extended Communities Attribute. <https://datatracker.ietf.org/doc/html/rfc4360>
- **RFC 4684**: Constrained Route Distribution for Border Gateway Protocol/MultiProtocol Label Switching (BGP/MPLS) Internet Protocol (IP) Virtual Private Networks (VPNs). <https://datatracker.ietf.org/doc/html/rfc4684>
- **RFC 8277**: Using BGP to Distribute
  Label Information Extended to IPv6 and Additional SAFIs. <https://datatracker.ietf.org/doc/html/rfc8277>
- **RFC 9136**: BGP EVPN IP Prefix Route (Type 5). <https://datatracker.ietf.org/doc/html/rfc9136>
- **Linux Kernel Documentation**: MPLS Sysctl Specifications. <https://www.kernel.org/doc/Documentation/networking/mpls-sysctl.txt>
- **FRRouting Documentation**: BGP VRF Route Leaking / L3VPN. <https://docs.frrouting.org/en/latest/bgp.html#vrf-route-leaking-l3vpn>
