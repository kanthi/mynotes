---
title: Ansible Provisioning with Nix
---

# Ansible Provisioning with Nix

Ansible and NixOS operate on incompatible state models if applied to the same layer: Ansible mutates live hosts toward a desired state via imperative SSH tasks, whereas NixOS derives the entire system closure from an immutable declaration and switches generations atomically. Production teams still combine them effectively by assigning each tool a strict boundary: Nix packages and pins the Ansible control-node toolchain, while Ansible orchestrates external APIs, network gear, non-NixOS hosts, and initial NixOS bootstrapping.

## Packaging the Ansible Control Node with Flakes

Running Ansible from a host package manager or an unpinned `pip install` introduces drift across engineer laptops and CI runners: different `ansible-core` versions, mismatched `collections` (`community.general`, `ansible.posix`), and missing Python libraries (`netaddr`, `jmespath`, `hvac`, `boto3`). A Nix flake locks the Python interpreter, `ansible-core`, binary dependencies (`sshpass`, `openssh`, `sops`), and Galaxy collections into a single reproducible `devShell`.

```nix
# flake.nix
{
  description = "Pinned Ansible control-node environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        pythonEnv = pkgs.python312.withPackages (ps: with ps; [
          ansible-core
          boto3
          botocore
          hvac
          jmespath
          netaddr
          pyyaml
          requests
        ]);
      in
      {
        devShells.default = pkgs.mkShell {
          packages = [
            pythonEnv
            pkgs.ansible-lint
            pkgs.openssh
            pkgs.sshpass
            pkgs.sops
            pkgs.age
            pkgs.jq
          ];

          env = {
            ANSIBLE_CONFIG = "./ansible.cfg";
            ANSIBLE_ROLES_PATH = "./roles";
            ANSIBLE_COLLECTIONS_PATH = "./.ansible/collections";
            ANSIBLE_NOCOWS = "1";
          };

          shellHook = ''
            if [ ! -d .ansible/collections/ansible_collections ]; then
              echo "Install pinned collections with: ansible-galaxy collection install -r requirements.yml"
            fi
          '';
        };
      });
}
```

Pinning Galaxy collections requires a `requirements.yml` with explicit versions and verifying checksums or vendoring collections into a fixed-output derivation for air-gapped CI.

```yaml
# requirements.yml
---
collections:
  - name: ansible.posix
    version: "2.0.0"
  - name: community.general
    version: "10.4.0"
  - name: community.sops
    version: "2.0.2"
```

```ini
# ansible.cfg
[defaults]
inventory = ./inventory/hosts.yml
interpreter_python = auto_silent
retry_files_enabled = False
stdout_callback = ansible.builtin.default
result_format = yaml
host_key_checking = True

[ssh_connection]
pipelining = True
ssh_args = -o ControlMaster=auto -o ControlPersist=60s
```

> [!TIP]
> Set `ANSIBLE_COLLECTIONS_PATH` inside the repository (and gitignore `.ansible/`) rather than `~/.ansible`. That prevents stale user-global collections from shadowing the pinned versions in `requirements.yml`.

## Boundary Rules: Where Ansible Stops and NixOS Begins

Mixing imperative configuration management with NixOS system activation produces silent drift and broken rollbacks. Every host target falls into one of three operational roles:

| Target Layer | Owner | Rationale |
| :--- | :--- | :--- |
| OS packages, systemd units, `/etc`, kernel sysctls | NixOS | Atomic generations, rollback, zero-drift store closures |
| Network switches, firewalls, BMC/IPMI, SaaS APIs | Ansible | Devices lack Nix; APIs require imperative state transitions |
| Legacy Debian/RHEL hosts during migration | Ansible | Manages `/etc` and `apt`/`dnf` until replaced by NixOS |
| Day-0 bootstrap from rescue/cloud Linux to NixOS | Ansible + `nixos-anywhere` | Orchestrates SSH, disk encryption keys, and kexec handoff |

> [!CAUTION]
> Never run `ansible.builtin.package`, `ansible.builtin.lineinfile`, `ansible.builtin.copy` (targeting `/etc`), or `ansible.builtin.systemd` against NixOS-managed files or units. On the next `nixos-rebuild switch`, NixOS overwrites `/etc` symlinks and systemd unit files, erasing Ansible's changes—or worse, leaves orphaned state in `/var/lib` that breaks activation.

When Ansible must query or trigger something on a NixOS host (such as reading facts, checking cluster quorum, or running a one-shot database backup before a rolling upgrade), use read-only modules (`ansible.builtin.command` with `changed_when: false`, `ansible.builtin.uri`, or `ansible.builtin.wait_for`) and ensure the target NixOS host has Python available if Ansible modules are executed remotely.

```nix
# Enable minimal Python on NixOS targets only when Ansible modules run remotely
{ pkgs, ... }:
{
  environment.systemPackages = [ pkgs.python3 ];
}
```

If you only need `raw` SSH commands or `nixos-rebuild` / `colmena` orchestration, you can omit `python3` from the target NixOS closure entirely.

## Generating Dynamic Inventories from Flake Outputs

Maintaining a static `inventory/hosts.yml` alongside `flake.nix` guarantees that hostnames, IPs, and roles will eventually diverge. Because NixOS configurations are structured attribute sets, Ansible can consume a dynamic inventory script that evaluates `nix eval --json` directly from the flake.

Expose a lightweight `inventory` attribute or read `nixosConfigurations` directly:

```nix
# Inside flake.nix outputs
inventory = let
  mkHost = name: cfg: {
    ansible_host = cfg.config.networking.hostName;
    nixos_system = cfg.pkgs.stdenv.hostPlatform.system;
    tags = cfg.config.myOrg.roles or [ ];
  };
in
  builtins.mapAttrs mkHost self.nixosConfigurations;
```

An executable Python inventory script translates that JSON into Ansible's dynamic inventory schema:

```python
#!/usr/bin/env python3
import json
import subprocess
import sys


def evaluate_flake_inventory() -> dict:
    cmd = ["nix", "eval", ".#inventory", "--json"]
    raw = subprocess.check_output(cmd, text=True)
    return json.loads(raw)


def main() -> None:
    if "--list" not in sys.argv:
        print(json.dumps({}))
        return

    hosts = evaluate_flake_inventory()
    inventory: dict = {"_meta": {"hostvars": {}}, "all": {"children": []}}
    groups: dict[str, list[str]] = {}

    for hostname, meta in hosts.items():
        inventory["_meta"]["hostvars"][hostname] = {
            "ansible_host": meta["ansible_host"],
            "nixos_system": meta["nixos_system"],
            "ansible_user": "deploy",
        }
        for tag in meta.get("tags", []):
            groups.setdefault(tag, []).append(hostname)

    for group, members in sorted(groups.items()):
        inventory[group] = {"hosts": sorted(members)}
        inventory["all"]["children"].append(group)

    print(json.dumps(inventory, indent=2))


if __name__ == "__main__":
    main()
```

Test the generated inventory before running any playbook:

```bash
chmod +x inventory/nix_flake.py
ansible-inventory -i inventory/nix_flake.py --graph
```

> [!NOTE]
> `nix eval` caches pure evaluations in `~/.cache/nix/eval-cache-v*`. If you modify host metadata in uncommitted files inside a Git flake, either stage changes (`git add`) or pass `--no-eval-cache` in CI so the inventory never reflects stale commits.

## Bootstrapping NixOS Fleet Hosts with Ansible and nixos-anywhere

When provisioning bare-metal servers or cloud instances that boot into Debian/Ubuntu rescue images, Ansible can coordinate pre-flight checks, pass LUKS/SSH host keys from `sops`, and invoke `nixos-anywhere` locally via `delegate_to: localhost`.

```yaml
# playbooks/bootstrap-nixos.yml
---
- name: Bootstrap NixOS onto Linux rescue targets
  hosts: bootstrap_targets
  gather_facts: false
  serial: 2

  tasks:
    - name: Verify SSH reachability on rescue OS
      ansible.builtin.wait_for_connection:
        timeout: 120

    - name: Stage temporary host age/SSH keys into an ephemeral directory
      ansible.builtin.tempfile:
        state: directory
        prefix: nixos-keys-
      register: key_dir
      delegate_to: localhost

    - name: Decrypt and install host SSH private key for target
      ansible.builtin.copy:
        content: "{{ lookup('community.sops.sops', 'secrets/' + inventory_hostname + '/ssh_host_ed25519_key') }}"
        dest: "{{ key_dir.path }}/etc/ssh/ssh_host_ed25519_key"
        mode: "0600"
      delegate_to: localhost
      no_log: true

    - name: Run nixos-anywhere against target
      ansible.builtin.command:
        argv:
          - nix
          - run
          - github:nix-community/nixos-anywhere
          - --
          - --flake
          - ".#{{ inventory_hostname }}"
          - --extra-files
          - "{{ key_dir.path }}"
          - "root@{{ ansible_host }}"
      delegate_to: localhost
      register: bootstrap_result
      changed_when: true

    - name: Clean up ephemeral decrypted keys on control node
      ansible.builtin.file:
        path: "{{ key_dir.path }}"
        state: absent
      delegate_to: localhost
      when: key_dir.path is defined
```

For post-bootstrap OS updates, switch from Ansible to [OpenTofu Integration](02-opentofu-integration.md) for infrastructure lifecycle and [Fleet Deployments with Colmena](../13-platform-engineering/09-fleet-deployments-colmena.md) for atomic NixOS rollouts.

## Failure Modes and Hardening

- **Python interpreter mismatch on NixOS targets**: Ansible defaults to `/usr/bin/python3`, which does not exist on NixOS (only `/usr/bin/env` is standard). Set `interpreter_python = /run/current-system/sw/bin/python3` in `ansible.cfg` or per-host `ansible_python_interpreter` to avoid `MODULE FAILURE: /bin/sh: /usr/bin/python3: not found`.
- **Secrets leaking into Nix store via `env`**: Never pass API tokens or Vault passwords in `mkShell`'s `env` attribute or `shellHook` literals; `mkShell` writes its derivation to `/nix/store`, which is world-readable on multi-user systems. Load secrets at runtime via `sops exec-env` or `community.sops.sops`.
- **Unpinned `github:nix-community/nixos-anywhere` in playbooks**: Referencing a floating branch in CI breaks reproducibility. Add `nixos-anywhere` as a flake input in `flake.nix` and expose it in `devShells.default.packages` so the exact revision is locked in `flake.lock`.
- **Galaxy collection drift**: Without a lockfile for Galaxy collections, `ansible-galaxy collection install` resolves transitive dependencies dynamically. Commit a `requirements.yml` with exact versions and run `ansible-lint` in CI against the pinned `devShell`.
