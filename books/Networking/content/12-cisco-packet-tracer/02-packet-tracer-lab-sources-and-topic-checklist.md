# Free Packet Tracer Lab Sources, Topic Checklist & Custom Workflows

Once you finish the [10 core CCNA labs](01-ccna-10-core-labs.md), you need broader repetition across additional switching, routing, and security topics—ideally 40 to 60 labs before sitting the CCNA 200-301 exam. This guide summarizes the main free Cisco Packet Tracer lab sources, a 14-topic CCNA practice checklist, and practical workflows for building or modifying `.pkt` topologies.

Adapted from NetPilot's Cisco Packet Tracer labs collection guide (`netpilot.io/blog/cisco-packet-tracer-labs-collection`).

## Free Lab Sources at a Glance

| Source | Lab Quality | Pre-Configured? | Custom Topics? | Free? |
|---|---|---|---|---|
| **Cisco Networking Academy (Netacad)** | High (official) | Yes (`.pka` files) | No (fixed curriculum) | Yes (with account) |
| **Jeremy's IT Lab** | High | Yes (`.pkt` files) | No (CCNA-focused) | Yes |
| **Community `.pkt` downloads** | Variable | Yes | No | Yes (various sites) |
| **YouTube tutorials** | Variable | No (build along) | No | Yes |
| **NetPilot AI** | High | Yes (`.pkt` files) | Yes (any topic) | Yes (free tier) |

## Detailed Breakdown of Lab Sources

### Cisco Networking Academy (Netacad)

The official source for Cisco Packet Tracer and structured CCNA 200-301 labs.

- **What you get:** Official Cisco content aligned to CCNA objectives, progressive difficulty from beginner to advanced, and auto-graded **`.pka` (Packet Tracer Activity)** files that score completed objectives automatically.
- **Limitations:** Requires enrolling in a course; labs are fixed and cannot be customized; `.pka` activity files differ from open `.pkt` topology files; some activities require instructor-led courses.

### Jeremy's IT Lab (Free CCNA Labs)

One of the most widely used free CCNA study series, pairing structured YouTube walkthroughs with downloadable **`.pkt`** topologies.

- **What you get:** Well-designed labs covering the full CCNA syllabus, free `.pkt` downloads, step-by-step video solutions, and an active learner community.
- **Limitations:** Strictly CCNA-focused (no CCNP/advanced enterprise labs), fixed scenarios, and requires desktop Packet Tracer installed locally.

### Community `.pkt` Repositories

Independent networking communities publish categorized lab packs:

- **PacketTracerNetwork.com** — categorized `.pkt` lab downloads.
- **GitHub** — search `"packet tracer labs"` for open-source study packs.
- **Reddit `r/ccna`** — community-shared troubleshooting and practice labs.
- **IpCisco.com** — 50+ Packet Tracer configuration examples.

**Verification caution:** Community lab quality varies widely—some topologies contain typos or outdated IOS syntax. Always verify running configs with `show` commands rather than assuming a downloaded `.pkt` file is exam-accurate.

### AI-Generated and Browser-Based Labs (NetPilot)

When an assignment or study goal requires a custom protocol mix (for example, 4-router multi-area OSPF with a stub area plus 2 switches running router-on-a-stick across 3 VLANs), AI lab generators such as NetPilot can produce a pre-cabled, pre-configured `.pkt` file from a plain-English description, or import an existing `.pkt` file to analyze, fix, or extend it. Browser-based real-CLI labs also cover devices that cannot run desktop Packet Tracer (such as Chromebooks or tablets).

**Mobile caveat:** Cisco Packet Tracer has Android and iOS apps, but their feature set is limited compared to the desktop release; use the desktop client (or a browser-based CLI lab) for full CCNA exam practice.

## CCNA 14-Topic Practice Checklist

Use this checklist to track coverage beyond the 10 core labs—especially topics like subnetting drills, Layer 3 SVI routing, EIGRP, Port Security, STP/RSTP election, and introductory eBGP:

| Topic | Difficulty | What to Practice |
|---|---|---|
| **Subnetting** | Beginner | Plan address blocks, apply masks, assign gateways, verify host ranges per subnet |
| **VLANs & Trunking** | Beginner | Create VLANs, assign access ports, configure 802.1Q trunks, verify with `show vlan brief` |
| **Static Routing** | Beginner | Configure static and default routes between subnets, verify with `show ip route` |
| **Inter-VLAN Routing** | Beginner–Intermediate | Router-on-a-stick and Layer 3 SVI routing, verify connectivity across VLANs |
| **OSPF** | Intermediate | Single-area and multi-area OSPF, interface cost manipulation, adjacency verification |
| **EIGRP** | Intermediate | Neighbor relationships, composite metrics, unequal-cost load balancing |
| **ACLs** | Intermediate | Standard, extended, and named ACLs, placement rules, verify with `show access-lists` |
| **SSH & Secure Access** | Intermediate | Hostname/domain, RSA keys, `transport input ssh`, disable Telnet, local credentials |
| **Port Security** | Intermediate | Sticky MACs, maximum MAC limits, violation modes (`protect`/`restrict`/`shutdown`), verify with `show port-security` |
| **NAT / PAT** | Intermediate | Static NAT, dynamic NAT pools, PAT (`overload`), verify with `show ip nat translations` |
| **STP / RSTP** | Intermediate | Root bridge election, port roles and states, Rapid STP convergence |
| **DHCP** | Intermediate | Router DHCP server pools, excluded addresses, relay agent (`ip helper-address`) |
| **EtherChannel** | Intermediate | LACP and PAgP negotiation modes, verify with `show etherchannel summary` |
| **BGP** | Advanced | eBGP peering, prefix advertisement, path selection |

## Time-Efficient Workflow: Building Your Own `.pkt` Library

Building every topology from a blank canvas wastes time on cabling instead of protocol behavior. A faster loop:

1. **Start from an existing `.pkt` file** whose topology is close to what you want to practice.
2. **Modify and extend it:** Add a router or switch, renumber a subnet, or layer a new protocol (such as adding DHCP relay or an extended ACL on top of a working OSPF topology).
3. **Save as a new `.pkt` file** so you accumulate a reusable personal lab library.
4. **Graduate to real NOS images:** Once a Packet Tracer lab works cleanly, rebuild the same scenario on real Cisco IOS or in the [Containerlab Lab Workbook](../09-lab-workbook/index.md) to observe real control-plane and data-plane edge cases that simulators abstract away.
