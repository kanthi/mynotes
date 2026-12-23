---
title: "Chapter 14b — Ansible Network Collections, Zero Trust NetOps, and Ecosystem Updates (Late 2026)"
---

# Chapter 14b — Ansible Network Collections, Zero Trust NetOps, and Ecosystem Updates (Late 2026)

Network automation with Ansible evolves primarily through its **Content Collections** rather than `ansible-core` alone. Between late 2026 releases of the core Cisco/netcommon collections, **Arista AVD 6.5.0**, and **NetBox 3.24.0**, three production themes stand out: deeper declarative coverage for VXLAN/EVPN and telemetry, stricter credential and input-validation security, and tighter idempotency across resource module states.

## Core Network Collection Releases (Q4 2026)

Six core releases shipped across the primary networking collections:

- `ansible.netcommon` `8.8.0`
- `cisco.ios` `11.7.0` and `11.7.1`
- `cisco.nxos` `14.0.0` *(major release)*
- `cisco.iosxr` `13.0.0` and `13.0.1` *(major release)*

### Expanded Declarative Resource Modules

Five new resource modules moved previously CLI-template-only workflows into structured, idempotent state management:

| Platform | New / Expanded Modules | Capabilities Added |
| :--- | :--- | :--- |
| **Cisco NX-OS** | `nxos_evpn_vnis`, `nxos_nve_interface` | Declarative VXLAN/EVPN fabrics: per-VNI ARP suppression, multisite ingress replication, multicast groups, plus spanning-tree, storm-control, auto-negotiation, and NVE overlay options |
| **Cisco IOS XE** | `ios_flow_monitor_global`, `ios_flow_monitor_interfaces`, `ios_monitor_sessions` | Flexible NetFlow (records, exporters, samplers, monitors, interface bindings) and SPAN / ERSPAN source sessions |
| **Cisco IOS XE (expanded)** | `ios_bgp_global`, `ios_l3_interfaces`, `ios_route_maps` | Multi-server BGP Monitoring Protocol (BMP), BGP peer-group declarations, TCP MSS clamping, and BGP large communities |

### Security Hardening in Connections and Inputs

Three security-focused changes directly reduce credential leakage and config-injection risk in CI/CD pipelines:

1. **Automatic credential redaction (`ansible.netcommon 8.8.0`)**: Credential options across `network_cli`, `libssh`, `netconf`, `httpapi`, `grpc`, and `enable` plugins are marked sensitive so **`ansible-core 2.22+`** automatically redacts passwords and private-key passphrases from task output—even when playbooks forget `no_log: true`.
2. **Command-injection protection (`cisco.ios`)**: BGP neighbor address and BMP server string fields now reject embedded carriage returns (`\r`) and line feeds (`\n`), blocking crafted inventory inputs from injecting extra CLI commands onto IOS XE devices.
3. **Clean SNMPv3 teardown (`cisco.nxos`)**: Stops emitting orphaned IPv4/IPv6 ACL removals after an SNMPv3 user has already been deleted, fixing teardown failures on NX-OS 7.x and 9.x.

### Idempotency Fixes and Breaking Changes

Most maintenance work targeted **state-engine accuracy**, where a bad diff produces an unintended production change:

- **`cisco.ios`**: `overridden` now removes absent logical interfaces and VRFs cleanly instead of leaving them stripped and shut down; stops emitting redundant `shutdown` commands on already-disabled interfaces; orders IP address removal ahead of replacement; and handles IOS XE's requirement to remove a route distinguisher before setting a new one in `ios_vrf_global`.
- **`cisco.nxos`**: Eliminates false-change reports on SVIs, loopbacks, `mgmt0`, and port-channels whose default administrative state NX-OS omits from `show running-config`, and fixes `purged` state in VRF modules.
- **`cisco.iosxr`**: Fixes `iosxr_bgp_neighbor_address_family` emitting an enable statement when negation was requested.

> [!WARNING]
> **Plan upgrades carefully for two breaking releases**:
> - **`cisco.nxos 14.0.0`**: Rewrites `nxos_igmp_snooping`, `nxos_vpc`, and `nxos_vpc_interface` as full 7-state resource modules. Flat top-level parameters move under `config`, and legacy `present`/`absent`/`default` states are removed.
> - **`cisco.iosxr 13.0.0`**: The gRPC connection plugin now requires `protobuf >= 3.20.0` and `grpcio >= 1.48.4` on the Ansible controller (other connection plugins are unaffected).

## Partner Ecosystem: Arista AVD 6.5.0 and NetBox 3.24.0

### Arista AVD 6.5.0 (`arista.avd`)

Arista's Python/Ansible fabric automation framework (`PyAVD` + certified `arista.avd` collection) added four notable capabilities:

- **`ansible-core 2.22.x` qualification** (`>=2.16.0, <2.23.0`).
- **Containerlab digital twin (preview)**: Generates Containerlab topologies and EOS startup configurations directly from existing AVD fabric data models so teams can validate changes in a digital twin (alongside ANTA tests) before pushing to hardware.
- **Reusable configuration profiles**: Shared profiles for DNS, NTP, CloudVision, and AAA reduce repetition while allowing per-device overrides.
- **IPv6 underlay EVPN fabrics**: Validated L3 Leaf-Spine VXLAN EVPN multistage designs using an IPv6 numbered eBGP underlay and eBGP overlay.

### NetBox Certified Collection (`netbox.netbox 3.24.0`)

Now Red Hat Ansible Certified for `ansible-core 2.16+`, `netbox.netbox 3.24.0` adds modules for data sources and contact assignments, supports custom HTTP headers for SSO-fronted or reverse-proxied NetBox instances, and reduces false idempotency diffs against existing objects.

## Operationalizing Zero Trust NetOps with Automation

Traditional perimeter-only security breaks down across hybrid cloud and distributed edge fabrics. Treating automation as a Zero Trust control plane rests on four operational pillars:

1. **Authoritative visibility and inventory**: Aggregate normalized multi-vendor device state against a Source of Truth (such as NetBox) before making policy decisions.
2. **Drift-free policy enforcement**: Apply standardized ACLs, VRFs, and segmentation rules declaratively so manual ad-hoc edits cannot silently weaken posture.
3. **Event-driven remediation**: Connect telemetry and security alerts to **Event-Driven Ansible** to execute bounded, repeatable containment workflows (such as isolating a port or updating a filter).
4. **Governance and auditability**: Keep approvals, RBAC, and version-controlled audit trails around every automated change rather than relying on ad-hoc operator scripts.

## Related Chapters

- [Chapter 14 — The Cisco Collections](14-the-cisco-collections.md) — Core Cisco collection patterns and module structure.
- [Chapter 15 — Resource Modules in Depth](15-resource-modules-in-depth.md) — Understanding the 7 resource module states (`merged`, `replaced`, `overridden`, `deleted`, `purged`, `rendered`, `parsed`).
- [Chapter 19 — Source of Truth](19-source-of-truth.md) — Integrating NetBox as a dynamic inventory and data model.
- [Chapter 32 — AWX and Ansible Automation Platform](32-awx-and-ansible-automation-platform.md) — Enterprise governance, RBAC, and Event-Driven Ansible.

## Additional Resources

- [Q4 recap: Why network automation is a strategic priority for modern infrastructure (Red Hat Blog)](https://www.redhat.com/en/blog/q4-recap-why-network-automation-strategic-priority-modern-infrastructure) — Source release summary for Q4 2026 Ansible collections, Arista AVD 6.5.0, and NetBox 3.24.0.
