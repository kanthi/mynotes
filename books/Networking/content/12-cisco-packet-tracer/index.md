---
title: Intro
---

# Intro

**Cisco Packet Tracer Labs** — Hands-on Cisco IOS practice for the CCNA 200-301 syllabus using Cisco's free network simulator. Unlike the Containerlab chapters elsewhere in this book, these labs run directly on macOS, Linux, or Windows with zero container images or Linux VM setup required.

## Recommended Device Models

Use these default devices in Packet Tracer unless a lab calls for a different model:

| Role | Recommended Packet Tracer Model | Notes |
|---|---|---|
| Access / Distribution Switch | **Cisco 2960** | Covers VLANs, 802.1Q trunks, STP/RSTP, and LACP EtherChannel |
| Router | **Cisco 2911** or **4331** | Covers SSH, router-on-a-stick, static/OSPF routing, DHCP, NAT/PAT, and ACLs |
| Multilayer (L3) Switch | **Cisco 3650** | Use when practicing SVIs and Layer 3 switching instead of router-on-a-stick |

## Getting Packet Tracer and Practicing Effectively

Cisco Packet Tracer is free from Cisco Networking Academy or Skills for All after creating an account.

- **Attempt tasks before checking solutions:** Build the topology and type the IOS commands from memory first, then compare against the reference configuration.
- **Save each lab as its own `.pkt` file:** Keep separate working copies so you can revisit or reset a topology without rebuilding links.
- **Break and troubleshoot after verifying:** Once every `show` command and ping passes, intentionally introduce a fault (wrong native VLAN, mismatched OSPF area, inverted ACL direction) and diagnose it using `show` output.
- **Time your simulations:** Aim to complete a core configuration and verification pass in about 10 minutes to match exam pacing.
- **Build repetition:** Complete each of the 10 core labs at least twice, then design your own variations across the syllabus (most successful CCNA candidates work through 40 to 60 labs total).

## CCNA v1.1 and v2.0 Scope

The 10 core labs cover the foundational skills shared by CCNA v1.1 and v2.0: device hardening and SSH, VLANs, trunks, inter-VLAN routing, EtherChannel, static and default routes, single-area OSPF, DHCP server and relay, NAT overload (PAT), and standard/extended ACLs. If you are preparing for CCNA v2.0, supplement these exercises with OSPFv3, HSRP status verification, AAA, and SFTP/SCP.

## Chapters in this part

| Chapter | File |
|---|---|
| [10 Core CCNA Packet Tracer Labs (With Solutions)](01-ccna-10-core-labs.md) | `01-ccna-10-core-labs.md` |
| [Free Packet Tracer Lab Sources, Topic Checklist & Custom Workflows](02-packet-tracer-lab-sources-and-topic-checklist.md) | `02-packet-tracer-lab-sources-and-topic-checklist.md` |
