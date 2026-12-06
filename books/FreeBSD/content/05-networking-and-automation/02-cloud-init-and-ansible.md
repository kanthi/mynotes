# Provisioning with cloud-init and Ansible

Cloud-init can establish first-boot identity and network configuration on supported FreeBSD images. Ansible can then manage packages, services, configuration files, and jail definitions after the host is reachable.

## Separate bootstrap from ongoing state

Use cloud-init for the minimum needed to get a host online: hostname, SSH keys, and a management account. Keep user-data free of long-lived secrets. Confirm the provider's datasource and image support before depending on cloud-init modules that may be Linux-specific.

Ansible should describe the desired state and be safe to run repeatedly. Use modules where available, handlers for service restarts, and templates for configuration. When a task must call a shell command, make it idempotent and check the result explicitly.

## Manage jails and VMs from inventory

Represent host roles and jail or VM definitions in inventory data. Encrypt credentials with Ansible Vault or a managed secret service, and limit privilege escalation to the tasks that require it. A playbook that provisions a Proxmox VM or FreeBSD jail should record the image, release, resource limits, and persistent storage separately from application configuration.

Run a check or dry-run mode where supported, review the diff, and apply to one test host first. Store the inventory and role versions in Git. Automation is useful when the recovery path is documented and the operator can see exactly what changed.
