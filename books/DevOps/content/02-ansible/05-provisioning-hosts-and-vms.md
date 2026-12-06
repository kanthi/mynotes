# Provisioning hosts and virtual machines

Ansible can configure a host after it is booted, while cloud-init or an image builder establishes the first-boot state. Separating these stages reduces the number of assumptions hidden inside a single playbook.

## Establish a minimal bootstrap

Use a supported base image and create a non-root administrative account with SSH access. Apply updates, set a hostname, configure time synchronization, and establish a firewall policy before installing application services. Keep a rescue console or rollback path when changing remote network settings.

## Provision virtual machines declaratively

For Proxmox or KVM, define CPU, memory, disk, network, and source image as inputs. A VM provisioning API can create the guest; Ansible can then configure its operating system and services. Keep the VM identity, cloud-init user data, and application secrets distinct.

Do not assume a successful VM creation means the guest is ready. Wait for the correct IP, verify SSH host keys, confirm disk expansion, and check that cloud-init completed before configuring services. Timeouts should fail with useful diagnostics rather than creating duplicate guests on retries.

Store provisioning variables with the project and test one rebuild from scratch. A repeatable image plus idempotent configuration is easier to maintain than a collection of remembered post-install commands.
