---
title: 'Netplan: YAML, Renderers, Bonds, VLANs, Bridges and try'
---

# Netplan: YAML, Renderers, Bonds, VLANs, Bridges and try

Netplan is Ubuntu's declarative network configuration abstraction. Instead of editing renderer-specific files by hand, you describe interfaces, bonds, VLANs, bridges, and routes in YAML under `/etc/netplan/*.yaml`, and Netplan compiles them into native configurations for either `systemd-networkd` or `NetworkManager`.

For a Linux lab host, Netplan handles the underlay plumbing that connects the physical NICs to lab bridges, trunk VLANs, and out-of-band management networks—while `netplan try` prevents locking yourself out of a remote host.

## How Netplan Compiles Configuration

Netplan is not a daemon; it is a configuration generator invoked at boot (`netplan generate`) or manually (`netplan apply` / `netplan try`).

```text
/etc/netplan/*.yaml (lexicographical merge, later files override earlier keys)
        │
        ▼  netplan generate
  ┌─────┴──────────────────────────┐
  ▼                                ▼
renderer: networkd           renderer: NetworkManager
/run/systemd/network/*.network  /run/NetworkManager/system-connections/*.nmconnection
```

> [!IMPORTANT]
> Choose **one** renderer per interface hierarchy. On headless servers and lab hosts, use `systemd-networkd` (`renderer: networkd`)—it starts earlier, handles complex bridge/VLAN/bond stacks deterministically, and has zero desktop GUI dependencies. Use `NetworkManager` only on laptops/workstations managing Wi-Fi and VPNs.

### File Permissions and Merge Order

Netplan reads `/lib/netplan/*.yaml`, `/etc/netplan/*.yaml`, and `/run/netplan/*.yaml` in lexicographical order. Configuration files containing credentials or static addressing must be readable only by `root` (`chmod 600 /etc/netplan/*.yaml`); otherwise Netplan logs warnings and tools may refuse sensitive keys.

## Static IPv4/IPv6 and Dual-Stack Server Config

A minimal headless lab host management interface using `networkd`:

```yaml
# /etc/netplan/01-mgmt.yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    enp1s0:
      dhcp4: false
      dhcp6: false
      addresses:
        - 192.0.2.10/24
        - 2001:db8:10::10/64
      routes:
        - to: default
          via: 192.0.2.1
        - to: default
          via: 2001:db8:10::1
      nameservers:
        addresses:
          - 192.0.2.53
          - 2001:db8:10::53
```

> [!NOTE]
> Modern Netplan (`0.104+`, standard in Ubuntu 22.04/24.04) deprecated `gateway4` and `gateway6` in favor of explicit `routes:` entries (`to: default`, `via: ...`). Using `gateway4` triggers deprecation warnings and fails strict validation in newer schemas.

## LACP Bonds (`802.3ad`)

When a lab host connects to a ToR switch with two physical uplinks, aggregate them into a bond before layering VLANs or bridges on top:

```yaml
# /etc/netplan/10-bond-uplink.yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    eno1: {}
    eno2: {}
  bonds:
    bond0:
      interfaces:
        - eno1
        - eno2
      parameters:
        mode: 802.3ad
        lacp-rate: fast
        mii-monitor-interval: 100
        transmit-hash-policy: layer3+4
      mtu: 9000
```

Key parameters:
- `lacp-rate: fast`: Sends LACPDU frames every 1 second (3-second timeout) instead of 30 seconds (90-second timeout). Match this on the switch port-channel.
- `transmit-hash-policy: layer3+4`: Hashes flows using IP + L4 port so single-MAC/multi-flow lab traffic distributes across both physical links.
- `mtu: 9000`: Sets jumbo frames on the bond (inherited by child VLANs/bridges if their MTU is `<= 9000`).

## VLANs and Linux Bridges for Lab Fabrics

To expose Containerlab nodes or KVM guests directly to external physical switch VLANs, build a VLAN subinterface on top of `bond0` and attach it to a Linux bridge (`br-lab100`), leaving the host without an IP on the transit bridge if it only forwards L2 frames:

```yaml
# /etc/netplan/20-vlans-bridges.yaml
network:
  version: 2
  renderer: networkd
  vlans:
    bond0.100:
      id: 100
      link: bond0
      mtu: 9000
    bond0.200:
      id: 200
      link: bond0
      mtu: 1500
  bridges:
    br-lab100:
      interfaces:
        - bond0.100
      parameters:
        stp: false
        forward-delay: 0
      dhcp4: false
      dhcp6: false
      accept-ra: false
    br-mgmt:
      interfaces:
        - bond0.200
      addresses:
        - 198.51.100.10/24
      routes:
        - to: default
          via: 198.51.100.1
```

Setting `stp: false` and `forward-delay: 0` on `br-lab100` prevents the bridge from blocking ports in `LISTENING`/`LEARNING` states for 30 seconds while lab containers boot. Setting `accept-ra: false` prevents the host from accidentally accepting an IPv6 Router Advertisement emitted by a lab router attached to `br-lab100`.

## Safe Rollout with `netplan try`

Never run `netplan apply` blindly on a remote host over SSH. Use `netplan try`, which validates syntax, applies the configuration, and starts a 120-second countdown timer. If you lose SSH connectivity and cannot press `Enter` to confirm, Netplan automatically rolls back to the previous configuration.

```bash
# 1. Validate YAML schema and permissions without touching live interfaces
sudo netplan generate

# 2. Apply with automatic 120-second rollback guard (customizable with --timeout)
sudo netplan try --timeout 60
```

> [!CAUTION]
> Always inspect `netplan status` and `ip -br link` after confirming `netplan try`. Some cloud images ship `/etc/netplan/50-cloud-init.yaml` which can conflict with custom files; if you replace cloud-init's networking, disable cloud-init network management via `/etc/cloud/cloud.cfg.d/99-disable-network-config.cfg` (`network: {config: disabled}`).

## Verifying and Debugging Netplan

Inspect the active state, generated backend files, and `systemd-networkd` logs:

```bash
# High-level view of interfaces, addresses, routes, and DNS
netplan status --all

# Inspect the actual systemd-networkd unit files Netplan generated
ls -l /run/systemd/network/
cat /run/systemd/network/10-netplan-br-lab100.netdev

# Debug networkd link negotiation and DHCP/SLAAC events
networkctl list
sudo journalctl -u systemd-networkd -n 50 --no-pager
```

## Common Failure Modes

| Symptom | Cause | Resolution |
| :--- | :--- | :--- |
| `netplan try` hangs or drops SSH immediately | Wrong gateway, missing `routes:` on management interface, or parent NIC renamed | Wait for `--timeout` rollback; verify interface names with `ip -br link` |
| Bridge stays `NO-CARRIER` | Underlying physical NIC or VLAN interface is down or has no link | Check `networkctl status <nic>` and physical switch port state |
| Host receives a lab router's IPv6 default route | `accept-ra` defaults to enabled on Linux interfaces without explicit disable | Set `accept-ra: false` and `link-local: []` on lab-facing bridges |
| `Permissions for /etc/netplan/... are too open` | File mode `0644` allows non-root read | Run `sudo chmod 600 /etc/netplan/*.yaml` |
| Duplicate default routes across two NICs | Both DHCP and static configs install a `0.0.0.0/0` route | Disable DHCP on non-management NICs or set explicit route `metric:` values |
