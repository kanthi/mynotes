---
title: Persistent State in Containerlab Labs
---

# Persistent State in Containerlab Labs

Containers are ephemeral by design: when you run `containerlab destroy`, Docker removes each container's writable overlay layer, erasing any `write memory`, `commit`, or `/etc/frr/frr.conf` changes made interactively unless those files are mapped outside the container.

Reliable lab workflows depend on separating **ephemeral runtime state** (PIDs, sockets, routing tables) from **persistent configuration state** (`startup-config`, `binds`, and `containerlab save` snapshots).

## How Containerlab Handles Configuration Persistence

Containerlab stores all generated runtime files in `clab-<lab-name>/` beside your `.clab.yml` file. Inside that directory, each node gets its own subdirectory (`clab-<lab-name>/<node-name>/`) where Containerlab stages bind-mounted configs, flash directories, and identity files.

```text
my-lab/
├── fabric.clab.yml
├── configs/                  # Version-controlled golden startup configs
│   ├── r1.cfg
│   └── r2.cfg
└── clab-fabric/              # Created on deploy; removed only by --cleanup
    ├── topology-data.json
    ├── ansible-inventory.yml
    ├── r1/
    │   └── flash/            # Persistent bind mount for NOS state (e.g., cEOS)
    └── r2/
        └── config/
```

> [!CAUTION]
> Passing `--cleanup` to `containerlab destroy -t fabric.clab.yml --cleanup` deletes the entire `clab-<lab-name>/` directory, including any unsaved node flash directories inside it. Only use `--cleanup` when you have already saved or exported the configs you want to keep.

## `startup-config` vs. `binds`

Containerlab offers two primary mechanisms to inject configuration into a node:

### 1. `startup-config` (NOS-Aware Boot Config)

For full NOS images (`ceos`, `nokia_srlinux`, `cisco_xrd`, `vrnetlab` VMs), `startup-config` tells Containerlab to copy your file into the node's `clab-<lab>/<node>/` directory and mount it where that specific NOS expects its boot configuration.

```yaml
name: eos-lab

topology:
  nodes:
    spine1:
      kind: ceos
      image: ceos:4.33.1F
      startup-config: configs/spine1.cfg
```

Because Containerlab *copies* `configs/spine1.cfg` into `clab-eos-lab/spine1/flash/startup-config` on first deploy, subsequent `write memory` commands inside EOS modify the copy in `clab-eos-lab/spine1/flash/` rather than overwriting your original `configs/spine1.cfg` in Git.

### 2. `binds` (Direct Host-to-Container Mounts)

For `kind: linux` nodes (FRRouting, Alpine, GoBGP, BIRD), there is no universal NOS `startup-config` convention. Use `binds:` to mount files or directories directly from the host into the container:

```yaml
  nodes:
    r1:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/r1.conf:/etc/frr/frr.conf
```

> [!WARNING]
> Single-file bind mounts (`configs/r1.conf:/etc/frr/frr.conf`) mount the exact host inode into the container. If you run `write memory` inside FRR `vtysh`, FRR writes a temporary file and atomically `rename()`s it over `/etc/frr/frr.conf`—which fails with `EBUSY: Device or resource busy` on a single-file Docker bind mount! To allow `write memory` inside FRR, bind-mount the **parent directory** (`configs/r1:/etc/frr`) instead of individual files.

```yaml
  nodes:
    r1:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/r1:/etc/frr
```

Ensure `configs/r1/` is owned by UID/GID `101` (`frr` inside standard FRR images) or writable by the container process so `vtysh -w` succeeds.

## Capturing Live Changes with `containerlab save`

When you iterate interactively on a running topology (tuning BGP policies, fixing OSPF areas, or testing ACLs), run `containerlab save` before destroying the lab:

```bash
# Trigger running-to-startup config save across all supported nodes
sudo containerlab save -t fabric.clab.yml
```

What `containerlab save` does per `kind`:
- **`ceos`:** Executes `Cli -p 15 -c "copy running-config startup-config"` inside the container, updating `clab-<lab>/<node>/flash/startup-config`.
- **`nokia_srlinux`:** Runs `sr_cli` `save startup` and writes `clab-<lab>/<node>/config/config.json`.
- **`linux` (FRR):** If you want to extract FRR running config to your Git `configs/` folder, capture `vtysh -c "show running-config"` explicitly:

```bash
sudo docker exec clab-fabric-r1 vtysh -c "show running-config" > configs/r1/frr.conf
```

## Re-Deploying Without Losing State vs. Clean Reset

Understanding the difference between `destroy`, `reconfigure`, and `--cleanup` prevents accidental data loss:

| Command | Containers & `veth` | `clab-<lab>/` Directory | Result on Next `deploy` |
| :--- | :--- | :--- | :--- |
| `containerlab destroy -t topo.clab.yml` | Removed | **Preserved** | Reuses saved `flash/` / `config/` state in `clab-<lab>/` |
| `containerlab destroy -t topo.clab.yml --cleanup` | Removed | **Deleted** | Fresh boot from original `startup-config` / `binds` |
| `containerlab deploy -t topo.clab.yml --reconfigure` | Recreated | **Wiped & regenerated** | Clean reset to `startup-config` in one command |

> [!TIP]
> Keep `clab-*/` in your repository's `.gitignore`, and commit only `*.clab.yml` and `configs/`. After a `containerlab save`, copy updated startup configs from `clab-<lab>/<node>/...` back into `configs/` before running `--reconfigure` or `--cleanup`.

## Named Docker Volumes for Databases and Telemetry

When your lab includes observability containers (Prometheus, Grafana, InfluxDB, NetBox, or Suzieq), avoid ephemeral container storage and avoid slow `virtiofs` host mounts on macOS. Use named Docker volumes or dedicated host directories under `/var/lib/lab-data/`:

```yaml
  nodes:
    prometheus:
      kind: linux
      image: prom/prometheus:v3.2.0
      binds:
        - configs/prometheus.yml:/etc/prometheus/prometheus.yml:ro
        - prom_data:/prometheus
```

## Common Failure Modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `vtysh -w` fails with `Device or resource busy` | Single-file bind mount (`:/etc/frr/frr.conf`) prevents atomic `rename()` | Bind-mount the `/etc/frr` directory (`configs/r1:/etc/frr`) instead of the file |
| Edits to `configs/spine1.cfg` ignored on `deploy` | Previous `clab-<lab>/spine1/flash/startup-config` already exists | Run `containerlab deploy -t topo.clab.yml --reconfigure` to overwrite cached state |
| `Permission denied` writing config inside container | Host directory owned by `root` while container daemon runs as non-root UID (e.g., `frr:101`) | Set ownership (`chown -R 101:101 configs/r1`) or use `startup-config` |
| All interactive changes lost after `destroy` | Ran `destroy --cleanup` or never ran `containerlab save` | Run `containerlab save` and copy configs back to `configs/` before `--cleanup` |
