# Appendix D — Glossary

## Core Ansible & Execution Concepts

| Term | Definition |
| :--- | :--- |
| **`ansible.cfg`** | INI-style configuration file controlling inventory path, fork count, SSH timeouts, persistent connection idle timers, and callback plugins. |
| **AAP (Ansible Automation Platform)** | Red Hat's enterprise automation suite combining Automation Controller (upstream AWX), Automation Hub, Event-Driven Ansible, and Execution Environments. |
| **AWX** | Open-source upstream web UI, REST API, RBAC, credential vault, and job-scheduling engine for Ansible. |
| **Check Mode (`--check`)** | Dry-run execution flag instructing modules to report what *would* change without applying modifications to target devices. |
| **Collection** | Standard packaging format (`namespace.collection`, e.g., `cisco.ios`) distributing Ansible modules, plugins, and roles. |
| **Control Node** | The Linux/macOS host (or Execution Environment container) running `ansible-playbook` and initiating network connections. |
| **Diff Mode (`--diff`)** | Flag instructing supported modules and templates to display line-by-line before/after configuration deltas. |
| **Event-Driven Ansible (EDA)** | Rulebook engine that listens to webhook, syslog, Kafka, or telemetry streams and triggers targeted Ansible playbooks automatically. |
| **Execution Environment (EE)** | Immutable OCI container image bundling `ansible-core`, Python dependencies, OS libraries, and pinned Ansible collections built with `ansible-builder`. |
| **FQCN (Fully Qualified Collection Name)** | Explicit three-part module/plugin identifier (`namespace.collection.module`, e.g., `cisco.ios.ios_vlans`). |
| **Handler** | A special task triggered via `notify:` only when a task reports `changed`, executed once at the end of a play. |
| **Idempotency** | Property guaranteeing that applying the same playbook repeatedly yields the exact same desired state with zero unintended side effects after the first run. |
| **Role** | Reusable directory bundle (`tasks/`, `templates/`, `defaults/`, `vars/`, `handlers/`, `meta/`) encapsulating a complete network capability such as `base_mgmt` or `campus_access`. |

## Network Connection & Protocol Terms

| Term | Definition |
| :--- | :--- |
| **`ansible_network_os`** | Mandatory host/group variable identifying the target network OS (`cisco.ios.ios`, `arista.eos.eos`, `junipernetworks.junos.junos`, `fortinet.fortios.fortios`). |
| **`become` / `enable`** | Privilege escalation mechanism elevating an unprivileged SSH session into privileged EXEC/config mode (`ansible_become_method: enable`). |
| **gNMI (gRPC Network Management Interface)** | Streaming-telemetry and YANG configuration RPC protocol over HTTP/2 and gRPC, often paired with Ansible/Nornir for real-time state validation. |
| **`httpapi`** | Persistent connection plugin communicating with network device REST/JSON-RPC APIs over HTTPS (FortiOS, Arista eAPI, NX-API). |
| **`netconf`** | Persistent connection plugin communicating over NETCONF/SSH (TCP 830) with structured XML/YANG datastores (Junos, IOS-XR, IOS-XE). |
| **`network_cli`** | Persistent connection plugin managing interactive SSH CLI sessions using vendor terminal and `cliconf` plugins. |
| **Persistent Connection** | Background socket/SSH worker (`ansible-connection`) kept open across tasks so a playbook does not re-authenticate on every single module call. |
| **Resource Module** | Schema-driven network module supporting `merged`, `replaced`, `overridden`, `deleted`, `gathered`, `rendered`, and `parsed` states. |

## Data Modeling, Templating & Source of Truth

| Term | Definition |
| :--- | :--- |
| **Dynamic Inventory** | Inventory plugin (such as `netbox.netbox.nb_inventory` or Containerlab YAML) that queries an external system at runtime rather than reading static host lists. |
| **Facts** | Structured key/value metadata automatically gathered from devices (model, OS version, serial number, interfaces, routing state). |
| **Group Vars / Host Vars** | Directory hierarchy (`group_vars/`, `host_vars/`) assigning shared site/role variables and device-specific overrides cleanly outside playbooks. |
| **Inventory** | Static YAML file or dynamic plugin output defining managed hosts, group hierarchies, and host/group variables. |
| **Jinja2** | Python templating engine used by Ansible to render dynamic configuration files and transform variables via filters (`ipaddr`, `default`, `selectattr`). |
| **JSON Schema** | Declarative validation schema used with `ansible.utils.validate` in CI to catch malformed VLAN, IP, or BGP YAML models before rendering templates. |
| **Source of Truth (SoT)** | Authoritative data store (such as NetBox, Nautobot, or Git-tracked YAML) defining the *intended* state of the network. |
| **TextFSM / TTP** | Template-based CLI parsers (used via `ansible.utils.cli_parse` and `ntc-templates`) that turn unstructured `show` output into structured lists and dicts. |
| **Variable Precedence** | Deterministic 22-level merge hierarchy deciding which variable value wins when defined in multiple places (extra vars `-e` always win; role `defaults/` rank lowest). |

## Security, Testing & Operations

| Term | Definition |
| :--- | :--- |
| **`ansible-lint`** | Static linter checking playbooks and roles for deprecated syntax, missing FQCNs, unsafe shell calls, and style violations. |
| **Batfish** | Offline network analysis engine that parses vendor configs to verify routing invariants, undefined references, and ACL reachability in CI. |
| **Containerlab** | Container-based network lab orchestrator used in CI to boot virtual FRR, Arista cEOS, and Nokia SR Linux topologies and export `ansible-inventory.yml`. |
| **Golden Configuration** | Approved baseline configuration rendered from templates and Source of Truth, compared nightly against live backups to detect unauthorized drift. |
| **Molecule** | Test framework for Ansible roles supporting lint, converge, idempotency, and verify stages against Docker/Containerlab targets. |
| **Vault (`ansible-vault`)** | Built-in AES-256 encryption tool for protecting passwords, API tokens, and private keys stored in Git repositories. |

## Related Reading

- [Appendix A — Ansible and Jinja2 Quick Reference](36-appendix-a-ansible-and-jinja2-quick-reference.md)
- [Appendix B — Module Cross-Reference](37-appendix-b-module-cross-reference.md)
- [Appendix C — Lab Build Guide](38-appendix-c-lab-build-guide.md)
