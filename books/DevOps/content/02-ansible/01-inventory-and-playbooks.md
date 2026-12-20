# Inventory and idempotent playbooks

## Roll out a fleet change in controlled batches

![Ansible agentless batch rollout](../../images/diagram-devops-ansible-batch-rollout.svg)

The same play can configure a handful of hosts or a large fleet, but fleet size changes the failure strategy. I define clear inventory groups, check connectivity and privilege escalation first, then target a canary before increasing `serial` batch sizes. The play should be idempotent, expose failures per host, and preserve enough progress information to resume without repeating unsafe actions.

Installing a monitoring agent is a good example: verify the downloaded release and checksum, install a dedicated service account, install a managed service definition, enable it at boot, and confirm the endpoint responds. Keep distribution-specific service management explicit instead of assuming every host uses systemd. The same approach applies to other agents and baseline configuration.

The [fleet automation walkthrough](https://medium.com/@soumyayadav2745/ansible-automating-hundreds-of-servers-with-a-single-playbook-67dbd52a8d8b) and [Node Exporter playbook example](https://medium.com/@ayomidegiwaa/automating-node-exporter-installation-across-linux-servers-with-ansible-7628e06909f1) prompted these rollout notes.

Ansible connects to hosts, gathers facts, and applies tasks using modules or commands. Its agentless model is convenient for Linux administration, but the operator still needs to manage SSH identities, privilege escalation, version compatibility, and host availability.

## Model hosts and groups

Use inventory groups to describe stable roles such as `web`, `database`, or `proxmox`. Put shared variables at the narrowest level where they remain understandable. Avoid duplicating credentials or connection settings across every host.

An inventory can be static for a small lab or generated from a cloud or virtualization API. Validate that dynamic inventory returns the expected groups before running a play with privilege escalation.

## Prefer modules to shell commands

Modules know how to inspect and change state. A package module can install a package only when absent; a shell command may run every time and report a change even when nothing changed. When a command is unavoidable, use `creates`, `removes`, or a `changed_when` condition and document the assumptions.

```yaml
- name: Ensure the web server is installed
  ansible.builtin.package:
    name: nginx
    state: present
```

Run `ansible-playbook --check --diff` when the modules support it, then apply to one canary host. Check mode is an aid, not a perfect simulation; some modules cannot predict the final state without making changes.

## Handle partial failure

Use handlers for service restarts, timeouts for remote commands, and serial batches for fragile fleets. A playbook should report which host failed and leave enough state to resume safely. Do not suppress errors merely to make the pipeline green.
