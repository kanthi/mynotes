# Vault and secret handling

## Protect SSH access to managed hosts

Ansible normally relies on SSH, so first establish host identity and a least-privilege account. Prefer public-key or short-lived certificate authentication for routine automation. If a legacy environment requires a password, store it encrypted with Ansible Vault, load it through a protected prompt or secret store, and keep `sshpass` off untrusted runners. Never enable password authentication broadly just to make a playbook work; if it must be enabled temporarily, limit the source addresses and account, then remove the exception.

Pre-populate or verify host keys through a trusted channel. Disabling host-key checking makes unattended runs easier but removes protection against connecting to an impostor. Also ensure that play output, debug tasks, shell history, and CI logs do not expose decrypted values. The [password-based Ansible SSH with Vault walkthrough](https://medium.com/@duncank.njuguna/ansible-ssh-password-access-secured-with-ansible-vault-51841d83af58) is a useful case study in handling a constrained legacy setup.

Ansible Vault encrypts variables or files at rest in the repository. It does not protect a secret after decryption, so limit who can run the play and where decrypted values may appear.

## Keep secret scope narrow

Use separate vault files or credentials for environments with different access boundaries. Do not put a production token in a development inventory just because the playbook can use it. Store vault passwords in a managed credential provider or a protected runner secret, not in the repository.

Avoid printing secret variables with debug tasks. Ensure logs, diffs, and failure output do not contain values. Rotate credentials after exposure and remove them from downstream systems as well as Git history.

## Choose between encrypted files and a secret service

Vault is practical for a small set of deployment values reviewed with code. A central secret manager can provide dynamic credentials, auditing, and rotation for larger environments. The two can coexist: Ansible retrieves a short-lived secret at run time and configures the target without storing a long-lived copy in Git.

When using HashiCorp Vault, define authentication and policy before adding automation. A token with broad read access defeats path-level separation. Test renewal, revocation, and outage behavior; a deployment should fail safely if its secret source cannot be reached.
