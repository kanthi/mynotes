# Lesson 44 — Management Approaches and Infrastructure as Code

## Why this matters on the exam

CCNA tests comparing traditional device-by-device CLI management against controller-based architectures (**Cisco Catalyst Center** and **Cisco Meraki**), SDN planes (control/data/management), APIs (REST/NETCONF/RESTCONF), JSON/YAML syntax, and **Infrastructure as Code (IaC)**.

## Three places for control

1. **Traditional (Distributed) Management:** Each switch/router runs its own independent control plane and is configured box-by-box over SSH. Hard to keep consistent across 200 sites.
2. **On-Premises Controller (Cisco Catalyst Center / DNA Center):** Centralized software controller manages Catalyst switches, routers, and WLCs via **Southbound APIs** (NETCONF/RESTCONF/SSH/SNMP) and exposes **Northbound REST APIs** to ITSM/automation apps.
3. **Cloud-Managed Controller (Cisco Meraki):** Zero-touch cloud dashboard manages branch firewalls, switches, and APs over HTTPS—ideal for lean IT teams across distributed retail/branch sites.

## Planes in a controller network

- **Data Plane (Forwarding):** ASICs/hardware forwarding frames and packets at wire speed (stays on the switches/routers!).
- **Control Plane:** Routing/switching intelligence (OSPF, STP, or centralized SDN fabric controller).
- **Management Plane:** Configuration, telemetry, SSH, SNMP, RESTCONF, and controller dashboards.

## Automation: from typing to describing

Instead of SSHing into 60 switches to type `ntp server 10.10.30.10` (error-prone, drifts over time), automation uses structured data and APIs to push uniform state reliably.

## Interfaces for programs

- **REST API (HTTP/HTTPS + JSON):** Uses CRUD verbs—**`GET`** (read), **`POST`** (create), **`PUT`** (full replace), **`PATCH`** (partial update), **`DELETE`** (remove). Stateless; uses HTTP status codes (`200 OK`, `201 Created`, `401 Unauthorized`, `404 Not Found`).
- **NETCONF (SSH TCP 830 + XML + YANG):** Transactional network config protocol (supports candidate datastores & rollback).
- **RESTCONF (HTTPS TCP 443 + JSON/XML + YANG):** REST-style wrapper over YANG data models.

## JSON and YAML

Both serialize structured key-value data for APIs and automation tools:

**JSON** (strict quotes, braces `{}`, brackets `[]`, no comments):
```json
{
  "hostname": "HQ-ACC1",
  "vlans": [
    {"id": 10, "name": "USERS"},
    {"id": 20, "name": "VOICE"}
  ]
}
```

**YAML** (human-friendly indentation—**spaces only, never tabs**, supports `#` comments; used by Ansible):
```yaml
hostname: HQ-ACC1
vlans:
  - id: 10
    name: USERS
  - id: 20
    name: VOICE
```

## Imperative or declarative

- **Imperative (*how*):** Step-by-step commands (*"Create VLAN 10, then enter interface f0/1, then type..."*).
- **Declarative (*what*):** Describe the desired end state (*"Switch must have VLANs 10 and 20"*); the automation tool calculates what to add or remove so repeated runs are **idempotent** (zero unnecessary changes).

## Infrastructure as Code

**IaC** stores your network's desired state (VLANs, NTP, ACLs, topologies) as version-controlled **Git** files (YAML/JSON/Terraform/Ansible), reviewed via Pull Requests, validated in CI, and deployed consistently—eliminating configuration drift.

### Use case: 200 shops, two engineers

NetCo opens 200 small retail kiosks managed by just two network engineers. Typing CLI configs manually is impossible. Using **cloud-managed templates (Meraki) or Git-backed IaC templates**, a non-technical store manager plugs in a pre-claimed switch/AP, which downloads its exact VLANs, SSIDs, and VPN policy automatically in 5 minutes.

## Summary

Modern NetOps shifts from manual CLI typing to controller-based management (Catalyst Center / Meraki), YANG/REST APIs, JSON/YAML data formats, and Git-backed declarative Infrastructure as Code.

## Key Takeaways

- **Northbound APIs** connect apps/users to the controller; **Southbound APIs** (NETCONF/RESTCONF/SSH) connect the controller to network devices.
- REST HTTP verbs: **`GET`** (read), **`POST`** (create), **`PUT`/`PATCH`** (update), **`DELETE`** (remove).
- **JSON** uses braces/quotes (no comments); **YAML** uses space indentation (supports comments, used by Ansible).

## Exercise

### Exercise 44 — Choose the management and describe a switch as code

1. Write a valid **YAML** file (and its equivalent **JSON** object) describing `HQ-ACC1` with `hostname`, `mgmt_ip: 10.10.99.11/24`, `ntp_server: 10.10.30.10`, and a list of three VLANs (`10 USERS`, `20 VOICE`, `99 MGMT`).
2. Verify your JSON syntax has no trailing commas and your YAML uses 2-space indentation with zero tabs.

## Quiz

### Quiz 44 — Management approaches and Infrastructure as Code

1. In a controller-based SDN architecture, which API direction connects the controller **down** to routers and switches?
   - A. Northbound API
   - B. Southbound API
   - C. Eastbound API
   - D. Loopback API
2. Which HTTP REST method retrieves (reads) data from a controller without modifying any state?
   - A. `POST`
   - B. `PUT`
   - C. `GET`
   - D. `DELETE`
3. Which statement accurately compares **JSON** and **YAML**?
   - A. JSON supports `#` comments; YAML does not
   - B. YAML uses indentation (spaces) and supports `#` comments; JSON uses `{}`/`[]` and double-quoted keys with no comments
   - C. Both require XML closing tags
   - D. YAML uses tabs for indentation
4. What does **idempotency** mean in declarative Infrastructure as Code?
   - A. Running the same automation twice produces duplicate VLANs
   - B. Applying the same desired-state file multiple times converges to the exact same state with zero extra changes once compliant
   - C. Every switch must be rebooted after each run
   - D. Passwords are stored in plaintext

### Quiz 44 — Answer key and explanations

1. **B** — Southbound APIs (NETCONF, RESTCONF, OpenFlow, SSH) talk from controller to network devices; Northbound APIs talk from controller to external apps.
2. **C** — `GET` is read-only; `POST` creates, `PUT`/`PATCH` updates, `DELETE` removes.
3. **B** — YAML is whitespace-sensitive (spaces only) and allows `#` comments; JSON forbids comments and requires double quotes.
4. **B** — Idempotent declarative tools check current state and only modify what differs from desired state.
