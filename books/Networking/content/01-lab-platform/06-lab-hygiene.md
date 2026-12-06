---
title: Lab Hygiene
---

# Lab Hygiene

Virtual network labs create real kernel state: network namespaces, `veth` pairs, Linux bridges, Docker networks, and multi-gigabyte writable container layers. Without disciplined lifecycle management, leftover interfaces collide with new deployments, stale management subnets hijack production SSH sessions, and unpruned image layers fill root filesystems.

## Reproducible Repository Structure

Separate version-controlled intent from ephemeral runtime artifacts. Keep only topology definitions, startup configs, and automation playbooks in Git:

```text
my-evpn-lab/
├── .gitignore
├── lab.clab.yml
├── configs/
│   ├── spine1.cfg
│   └── leaf1.cfg
└── clab-my-evpn-lab/        # Runtime state (gitignored)
    ├── topology-data.json
    ├── ansible-inventory.yml
    └── spine1/
```

Add standard runtime outputs to `.gitignore` so secrets, SSH keys, and host-specific MAC/IP state are never committed:

```gitignore
# Containerlab runtime directories and backups
clab-*/
*.clab.yml.bak
.clab.*

# Netlab generated artifacts
netlab.snapshot.yml
host_vars/
group_vars/
ansible.cfg
hosts.yml
```

> [!TIP]
> Always pin exact NOS image tags or SHA256 digests in `.clab.yml` (for example `ghcr.io/nokia/srlinux:24.10.1` instead of `:latest`). A silent `:latest` pull mid-project can change CLI syntax or default BGP behavior and invalidate reproducible tests.

## Clean Teardown and Orphan Reclamation

Always tear down labs with `--cleanup` so Containerlab removes the runtime directory, Docker networks, and `veth` pairs together:

```bash
sudo containerlab destroy -t lab.clab.yml --cleanup
```

If a terminal closed mid-deploy or a node crashed, inspect and prune leftover host state:

```bash
# 1. List any running or exited lab containers
sudo containerlab inspect --all

# 2. Check for orphaned Docker networks and disk usage
docker network ls
docker system df

# 3. Prune unused networks, dangling images, and build cache
docker network prune -f
docker image prune -f

# 4. Verify no stale veth or clab bridges remain
ip -br link show | grep -E 'clab|veth' || echo "No stale lab interfaces"

# 5. Remove broken/dangling named network namespaces if any exist
ip netns list
```

## Management Subnet Isolation

By default, Containerlab creates a `clab` Docker bridge using `172.20.20.0/24` (and `3fff:172:20:20::/64` for IPv6). If your corporate VPN, cloud VPC, or home network overlaps with `172.20.20.0/24`, the host kernel's directly connected route to `clab` will shadow remote production hosts.

Override the management network explicitly per topology in `.clab.yml`:

```yaml
name: isolated-fabric
mgmt:
  network: clab-isolated
  ipv4-subnet: 172.31.250.0/24
  ipv6-subnet: fd00:172:31:250::/64
topology:
  nodes:
    r1:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
```

> [!WARNING]
> Running two topologies that share the same `mgmt.network` name and `172.20.20.0/24` subnet without static `mgmt-ipv4` assignments can cause IP collisions or break `destroy` cleanup if one topology removes the shared bridge.

## Saving State Before Destruction

Before destroying a lab after interactive CLI changes, export running configurations back to your `configs/` directory:

```bash
sudo containerlab save -t lab.clab.yml
```

Verify that `configs/` or the node's persistent config path captured your changes before running `destroy --cleanup`. See [Containerlab Persistent State](03c-containerlab-persistent-state.md) for node-specific save behavior across NOS kinds.

## Host Health Verification Script

Run a quick hygiene check before starting a new lab session or CI job:

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "=== Disk Usage (/var/lib/docker) ==="
df -h /var/lib/docker 2>/dev/null || df -h /

echo "=== Active Containerlab Topologies ==="
sudo containerlab inspect --all || true

echo "=== Residual Bridges / Veths ==="
ip -br link show type bridge | grep -E '^clab|^br-' || echo "None"
ip -br link show type veth || echo "None"

echo "=== Docker Disk Summary ==="
docker system df
```

## Failure-Mode Analysis

### `RTNETLINK answers: File exists` on `deploy`

- **Symptom**: `containerlab deploy` aborts while creating a link or bridge with `RTNETLINK answers: File exists`.
- **Cause**: A previous `deploy` was killed with `SIGKILL` or a container vanished without `destroy`, leaving a stale `veth` interface or `clab-*` bridge in the host namespace.
- **Fix**: Run `sudo containerlab destroy -t lab.clab.yml --cleanup`, then delete any remaining `veth` or bridge manually with `sudo ip link del <ifname>` and re-deploy.

### Management Subnet Hijacking VPN Traffic

- **Symptom**: SSH or HTTPS connections to `172.20.20.x` in a remote datacenter time out as soon as Containerlab starts.
- **Cause**: The local `clab` bridge installs a `/24` connected route (`metric 0`) that takes precedence over the VPN's `/16` or `/24` route.
- **Fix**: Define a dedicated, non-overlapping `mgmt.ipv4-subnet` (such as a slice of `198.18.0.0/15` RFC 2544 benchmarking space or `172.31.x.0/24`) in every `.clab.yml`.

### Root Filesystem Full (`100%` Used)

- **Symptom**: Containers fail to write logs, `vtysh` hangs, or `docker pull` fails with `no space left on device`.
- **Cause**: Unpruned NOS images (2–5 GB each), core dumps inside container overlay filesystems, and uncompressed `.tar` archives accumulate in `/var/lib/docker`.
- **Fix**: Check `docker system df`, remove unused images (`docker image prune -a --filter "until=168h"`), and configure Docker's `log-opts` (`max-size: "10m"`, `max-file: "3"`) in `/etc/docker/daemon.json`.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md)
- [Containerlab Persistent State](03c-containerlab-persistent-state.md)
- [Linux Networking for Lab Hosts](05-linux-networking-for-labs.md)
