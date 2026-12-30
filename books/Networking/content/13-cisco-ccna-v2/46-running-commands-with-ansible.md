# Lesson 46 — Running Commands with Ansible

## Why this matters on the exam

Ansible is the primary configuration management tool tested on the CCNA. You must recognize its **agentless push** architecture (SSH + Python on control node, YAML playbooks, inventory files), distinguish `ios_command` vs. `ios_config` vs. declarative resource modules, and interpret `--check` dry-run output.

## What Ansible is

- **Agentless:** Requires **zero software installed on routers/switches**—only standard **SSH** (unlike Puppet/Chef agents).
- **Push-based:** The Linux/macOS **Control Node** connects out to **Managed Nodes** (`HQ-R1`, `HQ-ACC1`, etc.) over SSH (`ansible.netcommon.network_cli`).
- **YAML Playbooks:** Human-readable, Git-versioned automation tasks.

## The inventory

An **inventory** (`inventory.yml`) lists devices, groups, and connection variables:
```yaml
all:
  vars:
    ansible_connection: ansible.netcommon.network_cli
    ansible_network_os: cisco.ios.ios
    ansible_user: netadmin
  children:
    switches:
      hosts:
        HQ-ACC1:
          ansible_host: 10.10.99.11
        HQ-ACC2:
          ansible_host: 10.10.99.12
```
*(Store passwords/secrets in **Ansible Vault**, never plaintext in Git!)*

## The first playbook: only look

Start safely with read-only **`cisco.ios.ios_command`** to collect `show` output across all switches:
```yaml
---
- name: Gather NTP and version status
  hosts: switches
  gather_facts: false
  tasks:
    - name: Check NTP status
      cisco.ios.ios_command:
        commands:
          - show ntp status
      register: ntp_out

    - name: Display output
      ansible.builtin.debug:
        var: ntp_out.stdout_lines
```

## The second playbook: change something

Use **`cisco.ios.ios_config`** for imperative IOS lines (with `save_when: modified` so changes persist to NVRAM!):
```yaml
---
- name: Configure NetCo NTP server
  hosts: switches
  gather_facts: false
  tasks:
    - name: Point switches to NetCo NTP
      cisco.ios.ios_config:
        lines:
          - ntp server 10.10.30.10
        save_when: modified
```

## Describe the goal instead of the lines

Modern **resource modules** (such as `cisco.ios.ios_ntp_global` or `cisco.ios.ios_vlans`) are **declarative and idempotent**: you describe the desired VLANs or NTP servers in structured YAML, and Ansible automatically generates the exact IOS delta (`merged`, `replaced`, `overridden`, or `deleted`).

## First the rehearsal

Always rehearse changes before touching production:
```bash
ansible-playbook -i inventory.yml ntp.yml --check --diff
```
`--check` performs a dry run without committing changes; `--diff` displays the exact before/after lines.

## Read the result

At the end of every run, read the **PLAY RECAP**:
```text
HQ-ACC1 : ok=2  changed=1  unreachable=0  failed=0
HQ-ACC2 : ok=2  changed=0  unreachable=0  failed=0
```
- `changed=1`: `HQ-ACC1` was updated to match desired state.
- `changed=0`: `HQ-ACC2` was **already compliant** (idempotency in action!).

## Two typical faults

1. **`unreachable=1`:** Wrong `ansible_host` IP, SSH disabled/blocked by `MGMT-SSH` ACL, or SSH host-key verification prompt.
2. **`failed=1` (authorization / privilege error):** User logged into User EXEC (`>`) without `ansible_become: true` and `ansible_become_method: enable`.

### Use case: 60 switches before lunch

NetCo retires its legacy NTP server (`10.10.30.9`) and migrates to `10.10.30.10` across 60 Catalyst switches. Typing manually would take 3 hours and miss 2 switches. Running a 12-line Ansible playbook with `--check --diff` first, then executing live updates all 60 switches, saves `startup-config`, and verifies `show ntp status` in **under 90 seconds**.

## Summary

Ansible automates Cisco IOS XE fleetwide over SSH using YAML inventories, read-only `ios_command`, `ios_config` / declarative resource modules, and `--check --diff` dry runs.

## Key Takeaways

- Ansible is **agentless** (SSH) and **push-based** using **YAML** playbooks.
- Always test first with **`--check --diff`** and confirm `changed=0` on a second run (idempotency).
- Never commit cleartext passwords in `inventory.yml`—use **Ansible Vault** or environment variables.

## Exercise

### Exercise 46 — Change the time server with Ansible

1. Write an `inventory.yml` targeting `HQ-R1` (`10.10.99.1`), `HQ-ACC1` (`10.10.99.11`), and `HQ-ACC2` (`10.10.99.12`).
2. Write a two-task playbook (`ntp_update.yml`) that configures `ntp server 10.10.30.10` (`save_when: modified`) and verifies with `show ntp status`.
3. Dry-run the syntax check (`ansible-playbook --syntax-check ntp_update.yml`, or execute against a CML-Free IOS XE node) and inspect the `PLAY RECAP`.

## Quiz

### Quiz 46 — Ansible for network devices

1. How does Ansible connect to Cisco IOS XE switches by default?
   - A. Installs a Ruby agent on flash
   - B. Agentless push over **SSH** (`network_cli`)
   - C. SNMPv1 traps
   - D. TFTP polling
2. What does running `ansible-playbook site.yml --check --diff` do?
   - A. Reboots all switches in the inventory
   - B. Performs a dry-run simulation showing what would change without applying changes to devices
   - C. Deletes `startup-config`
   - D. Generates an RSA 2048 keypair
3. In an Ansible `PLAY RECAP`, what does `ok=2 changed=0 failed=0` mean on the second run of a declarative playbook?
   - A. The playbook crashed before changing anything
   - B. The device is already in the desired state (**idempotent**)
   - C. The device was unreachable
   - D. SSH failed
4. Which file format do Ansible playbooks use?
   - A. XML
   - B. YAML
   - C. INI only
   - D. Binary `.pkt`

### Quiz 46 — Answer key and explanations

1. **B** — Ansible is agentless and pushes tasks over SSH (or NETCONF/RESTCONF).
2. **B** — `--check` enables check (dry-run) mode and `--diff` prints before/after config deltas.
3. **B** — Zero changes on a repeat run proves idempotency—the switch already matches desired state.
4. **B** — Ansible playbooks are written in YAML.
