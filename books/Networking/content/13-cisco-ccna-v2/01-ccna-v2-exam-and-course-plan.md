# Lesson 01 — The CCNA 200-301 v2.0 Exam and How to Use This Course

## Why this matters on the exam

Understanding the exam blueprint before memorizing commands keeps you from over-investing in low-weight topics while neglecting high-weight configuration and troubleshooting skills. Cisco writes every question directly against a published domain and action verb.

## What the CCNA exam is

The **Cisco Certified Network Associate (CCNA 200-301 v2.0)** exam is a 120-minute proctored assessment (~100–120 items, including multiple-choice, drag-and-drop, exhibit analysis, and live CLI simulation labs) that validates entry-to-associate-level competence in building, securing, troubleshooting, and operating enterprise networks running Cisco IOS and IOS XE.

## The five domains and their weights

| Domain | Topic Area | Weight | Course Lessons |
|---|---|---|---|
| **1** | Network Infrastructure and Connectivity | 25% | Lessons 01–16 |
| **2** | Switching and Network Access | 25% | Lessons 17–26 |
| **3** | IP Routing | 20% | Lessons 27–32 |
| **4** | Network Services and Security | 20% | Lessons 33–41 |
| **5** | AI, and Network Operations and Management | 10% | Lessons 42–46 |

Domains 1 and 2 together make up **half the exam**. Solid fundamentals in cabling, interfaces, subnetting, VLANs, trunks, EtherChannel, and Rapid PVST+ pay off in every later domain.

## One company, one story

Rather than disconnected toy topologies, this entire course follows **NetCo**, a growing mid-sized company with a Headquarters campus (`10.10.0.0/16`), Branch-1 (`10.20.0.0/16`), Branch-2 (`10.30.0.0/16`), a dual-ISP edge, wireless access points, IP phones, IoT cameras, and a small server virtualization cluster. Every new protocol layers onto the same NetCo topology in Cisco Packet Tracer.

## What changed between v1.1 and v2.0

CCNA 200-301 v2.0 modernizes the v1.1 blueprint around current enterprise operations:
- **Rebalanced five-domain structure:** Consolidates Network Fundamentals and IP Connectivity into clearer operational domains and elevates **AI, and Network Operations and Management (10%)**.
- **Agentic AI and safe prompting:** Introduces LLM/agentic AI terminology, guardrails, data sanitization, and verifying AI-generated troubleshooting output (Lessons 42–43).
- **Modernized protocols and security:** Stronger emphasis on **OSPFv3 for IPv6**, **SCP/SFTP** over plaintext TFTP/FTP, **AAA (TACACS+/RADIUS)**, **HSRP/VRRP state interpretation**, **WPA3-SAE**, and **IPv6 RA Guard** alongside Port Security, DHCP Snooping, and DAI.

## Read the verb: it tells you the question

Every blueprint objective starts with a verb that signals the exact depth you must master:

| Blueprint Verb | What Cisco Expects You to Do |
|---|---|
| **Describe / Explain** | Recognize concepts, definitions, and trade-offs in multiple-choice or drag-and-drop items. |
| **Compare** | Distinguish two technologies side by side (e.g., TACACS+ vs. RADIUS, TCP vs. UDP, Local vs. FlexConnect). |
| **Interpret** | Read `show` command output, routing tables, or diagrams to predict behavior or identify a fault. |
| **Configure and verify** | Type the exact IOS/IOS XE commands in a Packet Tracer/exam lab and validate with `show` commands. |
| **Troubleshoot** | Isolate a root cause from broken output and apply the minimal fix. |

### Worked example: one topic, three verbs

Take **HSRP (Hot Standby Router Protocol)**:
- *Explain* HSRP: Active router forwards packets for the virtual IP/MAC; Standby router monitors Hello timers and takes over on failure.
- *Interpret* `show standby brief`: Read `State` (`Active` vs. `Standby`), `P` (`preempt` enabled), `Priority`, and `Virtual IP` to determine which switch forwards traffic right now.
- *Configure and verify* (if required on another topic like OSPF): Enter `router ospf 1`, set `router-id`, bind interfaces, and verify `FULL` neighbors with `show ip ospf neighbor`.

## How the course is built

Every lesson follows a predictable rhythm: exam relevance, concise first-principles explanation, worked numerical or CLI examples, a realistic NetCo failure case, a hands-on Packet Tracer exercise, and a timed quiz with full answer explanations.

## Build your study plan

### Use case: eight weeks beside a full-time job

An engineer working 9-to-5 with **1.5 hours on weeknights** and **3 hours per weekend day** (~13.5 hours/week, ~108 hours total) can complete the course in 8 weeks:
- **Weeks 1–2 (Lessons 01–16):** Infrastructure, IPv4/IPv6 subnetting, wireless, DHCP. Drill subnetting 10 minutes daily.
- **Weeks 3–4 (Lessons 17–26):** Switching, trunks, EtherChannel, inter-VLAN routing, edge ports, CDP/LLDP, Rapid PVST+.
- **Week 5 (Lessons 27–32):** Routing table logic, static routes, OSPFv2, OSPFv3, HSRP/VRRP.
- **Week 6 (Lessons 33–41):** SSH/AAA, SCP/SFTP, NAT/PAT, DNS, IPsec VPNs, ACLs, L2 security.
- **Week 7 (Lessons 42–46):** Agentic AI, safe prompting, IaC, SNMP/Syslog, Ansible.
- **Week 8 (Lessons 47–49):** Integrated NetCo labs, exam strategy, 40-question mock exam, and targeted weak-domain review.

## Summary

CCNA 200-301 v2.0 rewards hands-on CLI fluency, fast subnetting, and disciplined reading of blueprint verbs across five weighted domains.

## Key Takeaways

- Domains 1 (25%) and 2 (25%) represent 50% of the exam score.
- Match your study depth to the blueprint verb: *configure and verify* demands Packet Tracer CLI repetition, while *interpret* demands reading `show` output accurately.
- Consistent daily labbing (90 minutes/day) beats weekend cramming.

## Quiz

### Quiz 01 — The exam and your plan

1. Which two CCNA 200-301 v2.0 domains together account for 50% of the exam?
   - A. IP Routing and Network Services & Security
   - B. Network Infrastructure & Connectivity and Switching & Network Access
   - C. Switching & Network Access and AI & Network Operations
   - D. IP Routing and Network Infrastructure & Connectivity
2. A blueprint objective says *"Interpret components of a routing table."* What skill is primarily tested?
   - A. Writing an Ansible playbook to push static routes
   - B. Reading `show ip route` output to determine next hop, AD, metric, and longest match
   - C. Reciting the RFC number for OSPF
   - D. Configuring BGP route maps from scratch
3. Which topic area was newly elevated into Domain 5 (10%) in CCNA 200-301 v2.0?
   - A. Frame Relay and RIPv1
   - B. Agentic AI, safe prompting, and modern network operations
   - C. Token Ring switching
   - D. MPLS Traffic Engineering
4. Why does this course reuse a single enterprise topology (NetCo) across all 49 lessons?
   - A. Packet Tracer only supports one `.pkt` file per computer
   - B. Real troubleshooting requires seeing how L2, L3, services, and security interact on the same devices
   - C. The exam only tests topologies with two routers
   - D. To avoid learning IP addressing

### Quiz 01 — Answer key and explanations

1. **B** — Network Infrastructure and Connectivity (25%) plus Switching and Network Access (25%) equal 50% of the blueprint.
2. **B** — *Interpret* means reading live or exhibit CLI output and predicting exact forwarding decisions.
3. **B** — Domain 5 is *AI, and Network Operations and Management* (10%), covering agentic AI, prompting guardrails, IaC, SNMP/Syslog, and Ansible.
4. **B** — Integrated scenarios (Lesson 47) test cross-domain interactions where a VLAN, ACL, or NAT rule breaks a seemingly unrelated service.
