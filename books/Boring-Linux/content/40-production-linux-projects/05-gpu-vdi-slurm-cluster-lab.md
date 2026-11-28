---
title: '05. Project: GPU VDI & SLURM Cluster Lab on Rocky Linux'
---

# Project: GPU VDI & SLURM Cluster Lab on Rocky Linux

Provision a multi-node **Rocky Linux 9 SLURM cluster** with **GPU-accelerated Virtual Desktop Infrastructure (VDI)** using **Ansible**, **Munge** authentication, **`slurmctld` / `slurmd`** GRES GPU scheduling, and **Prometheus + Grafana** observability via `node_exporter`, `dcgm-exporter`, and `prometheus-slurm-exporter`.

## Cluster Topology

```text
Ansible Control Host (inventory/slurm-lab.ini)
   ├── slurm-ctrl-01   (slurmctld, slurmdbd/MariaDB, munge, prometheus-slurm-exporter)
   ├── gpu-node-01     (slurmd, gres=gpu:1, NVIDIA driver, dcgm-exporter :9400, VDI/TigerVNC+VirtualGL)
   └── gpu-node-02     (slurmd, gres=gpu:1, NVIDIA driver, dcgm-exporter :9400, node_exporter :9100)
```

## Step 1: Ansible Role for Munge, SLURM, and GPU GRES

Synchronize UIDs/GIDs for `munge` and `slurm`, distribute `/etc/munge/munge.key` securely, and declare GPU Generic Resources (`gres.conf`) alongside cgroup task confinement (`cgroup.conf`):

```yaml
# ansible/roles/slurm_node/tasks/main.yml
- name: Install SLURM, Munge, and cgroup dependencies on Rocky Linux 9
  ansible.builtin.dnf:
    name:
      - munge
      - slurm
      - slurm-slurmd
      - nvidia-container-toolkit
    state: present

- name: Distribute shared Munge key
  ansible.builtin.copy:
    src: files/munge.key
    dest: /etc/munge/munge.key
    owner: munge
    group: munge
    mode: "0400"
  notify: Restart munge

- name: Render SLURM GRES configuration for GPUs
  ansible.builtin.copy:
    dest: /etc/slurm/gres.conf
    mode: "0644"
    content: |
      AutoDetect=nvml
      Name=gpu Type=l4 File=/dev/nvidia0
  notify: Restart slurmd
```

```ini
# /etc/slurm/slurm.conf (excerpt)
ClusterName=rocky-gpu-lab
SlurmctldHost=slurm-ctrl-01
GresTypes=gpu
SelectType=select/cons_tres
SelectTypeParameters=CR_Core_Memory
TaskPlugin=task/cgroup,task/affinity
ProctrackType=proctrack/cgroup
AccountingStorageType=accounting_storage/slurmdbd

NodeName=gpu-node-[01-02] CPUs=16 RealMemory=64000 Gres=gpu:l4:1 State=UNKNOWN
PartitionName=gpu-vdi Nodes=gpu-node-[01-02] Default=YES MaxTime=24:00:00 State=UP
```

## Step 2: Interactive GPU VDI Session via SLURM + VirtualGL

Launch hardware-accelerated remote desktops inside scheduled SLURM GPU allocations so VDI users share the same fair-share accounting and cgroup GPU limits as batch jobs:

```bash
# Request an interactive GPU VDI allocation with 1 GPU and 8 CPUs
salloc --partition=gpu-vdi --gres=gpu:l4:1 --cpus-per-task=8 --mem=16G --time=04:00:00 \
  srun --pty bash -c "vncserver :1 -geometry 1920x1080 && vglrun glxinfo | grep 'OpenGL renderer'"
```

## Step 3: Prometheus SLURM & GPU Exporters

Scrape queue depth, job wait times, node states, and GPU utilization/memory temperature from one Prometheus config:

```yaml
# prometheus-slurm-scrape.yml
scrape_configs:
  - job_name: slurm_controller
    static_configs:
      - targets: ["slurm-ctrl-01:8080"] # prometheus-slurm-exporter
  - job_name: gpu_nodes_dcgm
    static_configs:
      - targets: ["gpu-node-01:9400", "gpu-node-02:9400"]
  - job_name: linux_nodes
    static_configs:
      - targets: ["slurm-ctrl-01:9100", "gpu-node-01:9100", "gpu-node-02:9100"]
```

> [!TIP]
> Ensure `munge.key` permissions are strictly `0400` owned by `munge:munge` and NTP (`chronyd`) keeps clock skew under 1 second across all nodes; Munge rejects tokens with clock drift or permissive key file modes.

## Acceptance Drills

- Run `sinfo -N -l` and `scontrol show node gpu-node-01` and verify both GPU nodes register `STATE=idle` with `Gres=gpu:l4:1`.
- Submit two concurrent 1-GPU jobs and a third pending job via `sbatch`; verify `squeue` holds the third job in `PD (Resources)` and `prometheus-slurm-exporter` increments `slurm_queue_pending`.
- Drain `gpu-node-02` (`scontrol update NodeName=gpu-node-02 State=DRAIN Reason="maintenance"`) and verify Prometheus fires an alert on drained capacity while active jobs on `gpu-node-01` continue unaffected.
