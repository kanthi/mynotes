---
title: Containerlab Inspect, Graph, SSH and Inventory
---

# Containerlab Inspect, Graph, SSH and Inventory

Once a topology is deployed, daily operations revolve around four tasks: checking node health and management IPs, visualizing links, opening SSH/console sessions, and feeding accurate host inventories to Ansible, Python, or Go automation scripts. Containerlab provides built-in commands and machine-readable artifacts for all four.

## Inspecting Running Labs (`containerlab inspect`)

`containerlab inspect` queries Docker/containerd labels to list every node, container ID, image, state, and management IPv4/IPv6 address.

```bash
# Inspect a specific topology
sudo containerlab inspect -t triangle.clab.yml

# Inspect ALL running Containerlab topologies on the host
sudo containerlab inspect --all

# Display per-component containers (Containerlab v0.84.0+)
sudo containerlab inspect -t triangle.clab.yml --containers

# Output full JSON for scripting (pipe to jq; v0.84.0+ also reports network namespaces)
sudo containerlab inspect -t triangle.clab.yml --format json
```

Sample output:

```text
+---+---------------+--------------+------------------------+-------+---------+----------------+----------------------+
| # |     Name      | Container ID |         Image          | Kind  |  State  |  IPv4 Address  |     IPv6 Address     |
+---+---------------+--------------+------------------------+-------+---------+----------------+----------------------+
| 1 | clab-tri-r1   | 4f8a12c9b311 | quay.io/frrouting/frr  | linux | running | 172.20.21.2/24 | 2001:172:20:21::2/64 |
| 2 | clab-tri-r2   | 9a1d77e20c04 | quay.io/frrouting/frr  | linux | running | 172.20.21.3/24 | 2001:172:20:21::3/64 |
| 3 | clab-tri-r3   | c309b4e11f88 | quay.io/frrouting/frr  | linux | running | 172.20.21.4/24 | 2001:172:20:21::4/64 |
+---+---------------+--------------+------------------------+-------+---------+----------------+----------------------+
```

To inspect link-level interfaces and peerings across namespaces without exec'ing into each node:

```bash
sudo containerlab inspect interfaces -t triangle.clab.yml
```

### Interactive Terminal UI (`containerlab tui`, v0.84.0+)

Containerlab **v0.84.0** introduces a full-screen terminal UI for browsing deployed topologies, node states, and interfaces interactively without re-running `inspect` commands:

```bash
sudo containerlab tui
```

> [!NOTE]
> Starting in **v0.84.0**, Containerlab commands that do not interact with the container runtime (such as offline validation or graph generation from a static file) can run without `root`/`sudo`.

### Scripting with `topology-data.json`

Every deployed lab writes `clab-<lab-name>/topology-data.json`, which contains the exact node names, management IPs, container names, and link endpoints. Use `jq` to extract management IPs programmatically:

```bash
jq -r '.nodes | to_entries[] | "\(.key) \(.value."mgmt-ipv4-address")"' \
  clab-tri/topology-data.json
```

## Visualizing Topologies (`containerlab graph`)

`containerlab graph` parses a `.clab.yml` file (or live deployed lab), starts a local HTTP server (default port `50080`), and renders an interactive HTML topology graph using the Containerlab topology viewer (updated in **v0.84.0**, alongside the dedicated Containerlab GUI).

```bash
# Serve interactive topology graph on http://127.0.0.1:50080
containerlab graph -t triangle.clab.yml

# Bind to a custom port or render offline DOT/Draw.io output
containerlab graph -t triangle.clab.yml --srv :8080
containerlab graph -t triangle.clab.yml --dot
```

If you run Containerlab on a headless remote Linux server, forward port `50080` over SSH to your workstation (`ssh -L 50080:127.0.0.1:50080 lab-host`) and open `http://127.0.0.1:50080` locally.

> [!NOTE]
> Use `group:` and `labels:` (`graph-level`, `graph-icon`) in your `.clab.yml` to organize Spine/Leaf tiers cleanly in `containerlab graph`.

## SSH, `/etc/hosts`, and Container Exec

Containerlab automatically appends entries to `/etc/hosts` on the lab host for every running node using the pattern `clab-<lab-name>-<node-name>`:

```bash
# Connect via SSH using the auto-generated hostname (for NOS images with sshd)
ssh admin@clab-tri-r1

# Interactive exec directly via Containerlab v0.84.0+ (--stdin --tty)
sudo containerlab exec -t triangle.clab.yml --label clab-node-name=r1 --stdin --tty --cmd vtysh

# Or attach via docker exec for lightweight Linux/FRR containers without sshd
sudo docker exec -it clab-tri-r1 vtysh
sudo docker exec -it clab-tri-r1 sh
```

> [!TIP]
> Add `UserKnownHostsFile /dev/null` and `StrictHostKeyChecking no` in `~/.ssh/config` scoped strictly to `Host clab-*` so re-deploying a lab with regenerated SSH host keys never triggers `REMOTE HOST IDENTIFICATION HAS CHANGED` errors.

```text
# ~/.ssh/config
Host clab-*
  StrictHostKeyChecking no
  UserKnownHostsFile /dev/null
  LogLevel ERROR
```

### Packet Capture Tools

Containerlab integrates packet capture directly via `containerlab tools`:

```bash
# Capture packets on r1's eth1 interface and stream to stdout/file
sudo containerlab tools capture -n clab-tri-r1 -i eth1
```

## Generated Automation Inventories

Containerlab automatically generates `clab-<lab-name>/ansible-inventory.yml` and `clab-<lab-name>/nornir-simple-inventory.yml` on every `deploy`. Nodes are grouped by `kind` and by any `group:` defined in `.clab.yml`.

```bash
# Run an ad-hoc Ansible ping against all Containerlab nodes
ansible -i clab-tri/ansible-inventory.yml all -m ping

# List Nornir inventory hosts
cat clab-tri/nornir-simple-inventory.yml
```

| Artifact in `clab-<lab>/` | Consumer | Contains |
| :--- | :--- | :--- |
| `ansible-inventory.yml` | Ansible / AWX | `ansible_host`, `ansible_network_os`, `ansible_user`, groups |
| `nornir-simple-inventory.yml` | Nornir (`SimpleInventory`) | `hostname`, `platform`, `groups`, credentials |
| `topology-data.json` | Custom Python/Go scripts, CI pipelines | Full node metadata, `mgmt` IPs, link endpoints, MACs |

## Common Failure Modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `ssh admin@clab-tri-r1` returns `Connection refused` | Lightweight `frr` or `alpine` images do not run an `sshd` daemon by default | Use `docker exec -it clab-tri-r1 sh` (or `vtysh`) instead of SSH |
| `ssh` fails with `REMOTE HOST IDENTIFICATION HAS CHANGED` | Lab was re-deployed with new SSH host keys at the same management IP | Scope `UserKnownHostsFile /dev/null` to `Host clab-*` in `~/.ssh/config` |
| `containerlab graph` unreachable from laptop | Graph server binds to remote server loopback (`127.0.0.1:50080`) | Use `ssh -L 50080:127.0.0.1:50080 lab-host` |
| `ansible-inventory.yml` missing newly added node | `deploy` failed partway or inventory wasn't regenerated | Re-run `containerlab deploy` or `containerlab inspect` to verify all nodes are `running` |
