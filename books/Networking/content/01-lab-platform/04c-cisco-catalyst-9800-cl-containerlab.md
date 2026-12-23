---
title: "Running Cisco Catalyst 9800-CL in Containerlab"
---

# Running Cisco Catalyst 9800-CL in Containerlab

Not every network appliance has a dedicated Containerlab `kind`. When you want a **Cisco Catalyst 9800-CL** wireless LAN controller running alongside switches and routers in a Containerlab topology—to practice IOS XE wireless CLI, tag/profile/policy modeling, or WebUI workflows—you can package the official `C9800-CL` KVM `qcow2` image with a customized `vrnetlab` launcher and run it under Containerlab's `generic_vm` kind.

> [!NOTE]
> **Scope and entitlement**: Obtain `C9800-CL-universalk9.<version>.qcow2` (tested with `17.18.02`) through your own Cisco entitlement. This build targets a **controller CLI and WebUI management lab** running the Ultra Low VM profile (2 vCPUs, 6144 MiB RAM, 4 virtio NICs). Joining physical access points, passing live wireless client traffic, or testing HA SSO requires dedicated CAPWAP/wireless-management reachability and certificates beyond this single-node setup.

## Architecture and Management Traffic Path

Containerlab schedules the controller as a Docker container (`kind: generic_vm`), and an adapted `vrnetlab` Python launcher boots the `qcow2` disk inside QEMU/KVM with `virtio` storage and NICs.

For browser access to the controller's HTTPS GUI, traffic traverses three hops:

```text
Workstation Browser
  ──► Lab Host TCP 8443 (bound to LAN IP)
        ──► Container TCP 443
              ──► QEMU Guest HTTPS (GigabitEthernet1: 10.0.0.15/24 in VRF Mgmt-intf)
```

`10.0.0.15/24` is QEMU's internal user-mode management forwarding address inside `VRF Mgmt-intf`—your browser connects to the lab host's IP on port `8443`, never directly to `10.0.0.15`.

## Building the Custom `vrnetlab` Image

Because the Catalyst 9800-CL runs IOS XE, `vrnetlab`'s existing `cisco/csr1000v` launcher is a strong starting point: it already generates an IOS XE day-0 configuration ISO. However, four behaviors differ on the 9800-CL and must be adapted:

1. **VM hardware & NICs**: Allocate `ram=6144`, `smp="2"`, `driveif="virtio"`, `nic_type="virtio-net-pci"`, and `min_dp_nics=3` (4 guest interfaces total), with dynamic management MACs (`_static_mgmt_mac = False`).
2. **Routed management interface**: On the 9800-CL, `GigabitEthernet1` initializes as a Layer 2 switchport. Without `no switchport`, IOS XE rejects `vrf forwarding Mgmt-intf` and IP assignment.
3. **Hardened management & WebUI**: Generate a 3072-bit RSA key, restrict VTY lines to `transport input ssh`, and enable `ip http authentication local` plus `ip http secure-server`.
4. **SSH-banner readiness instead of serial-console polling**: First boot on the 9800-CL frequently switches output to virtual VGA even when `platform console serial` is present. Waiting on serial prompts (`CVAC-4-CONFIG_DONE`) stalls the launcher indefinitely.

### 1. Stage Upstream `vrnetlab` Files

Pin `srl-labs/vrnetlab` to a known revision so launcher adaptations apply cleanly:

```bash
git clone https://github.com/srl-labs/vrnetlab.git vrnetlab-9800
cd vrnetlab-9800
git checkout da55d7cf48c1674422100a3bec2612f375dc1f4f

mkdir -p custom-cat9800
cp cisco/csr1000v/docker/launch.py custom-cat9800/launch.py
cp common/vrnetlab.py common/healthcheck.py custom-cat9800/
cp LICENSE custom-cat9800/LICENSE.vrnetlab
cd custom-cat9800

# Place your Cisco QCOW2 image here:
# C9800-CL-universalk9.17.18.02.qcow2
```

### 2. Adapt `launch.py` and Replace `healthcheck.py`

Update `launch.py` so `bootstrap_spin()` polls `127.0.0.1:22` for an actual `SSH-` banner from IOS XE rather than blocking on serial output. Likewise, replace `healthcheck.py` with a guest-aware SSH banner check, because QEMU binds its forwarding socket well before IOS XE finishes booting:

```python
#!/usr/bin/env python3
"""Require a real guest SSH banner rather than QEMU's listening socket."""
import socket
import sys

try:
    with socket.create_connection(("127.0.0.1", 22), timeout=2) as probe:
        probe.settimeout(2)
        ready = probe.recv(256).startswith(b"SSH-")
except OSError:
    ready = False

print("Guest SSH ready" if ready else "Guest is booting or SSH is unavailable")
sys.exit(0 if ready else 1)
```

### 3. Build the Container Image

Create a minimal `Dockerfile` on top of `ghcr.io/srl-labs/vrnetlab-base:0.3.0`:

```dockerfile
FROM ghcr.io/srl-labs/vrnetlab-base:0.3.0
ENV VERSION=17.18.02
COPY C9800-CL-universalk9.17.18.02.qcow2 /
COPY *.py /
EXPOSE 22 443 830 5000 10000-10099
```

Build and inspect the image:

```bash
docker build -t vrnetlab/cisco_cat9800:17.18.02 .
docker image inspect vrnetlab/cisco_cat9800:17.18.02 \
  --format '{{.RepoTags}} {{.Os}}/{{.Architecture}}'
```

## Deploying a Single-Node Containerlab Topology

Keep credentials out of shell history and YAML files by exporting them interactively and preserving only those two variables across `sudo`:

```bash
mkdir -p ~/labs/cat9800 && cd ~/labs/cat9800
read -rp "Lab host LAN IP for HTTPS: " LAB_BIND_IP
export LAB_BIND_IP
read -rsp "Choose the lab admin password: " WLC_PASSWORD
echo
export WLC_PASSWORD
```

Define `cat9800.clab.yml` using `kind: generic_vm`:

```yaml
name: cat9800
topology:
  nodes:
    wlc:
      kind: generic_vm
      image: vrnetlab/cisco_cat9800:17.18.02
      ports:
        - "${LAB_BIND_IP}:8443:443"
      env:
        USERNAME: admin
        PASSWORD: "${WLC_PASSWORD}"
```

Validate and deploy:

```bash
sudo --preserve-env=LAB_BIND_IP,WLC_PASSWORD containerlab validate -t cat9800.clab.yml
sudo --preserve-env=LAB_BIND_IP,WLC_PASSWORD containerlab deploy -t cat9800.clab.yml
sudo containerlab inspect -t cat9800.clab.yml
```

> [!TIP]
> Expect a fresh C9800-CL boot to take roughly **6–8 minutes**. Docker will report the container as `unhealthy` during initialization; do not treat a two-minute health timeout as a failed boot.

## Debugging the Two Classic First-Boot Failures

### Failure 1: Silent Serial Console

During first boot, serial output often prints early chassis initialization messages and then goes completely quiet while the guest continues booting on its **virtual VGA display**—even when `platform console serial` is configured.

If management is unreachable and you need to inspect or type into the VGA console, you can talk directly to QEMU's monitor socket (`127.0.0.1:4000` inside the container) to inject `sendkey` events and capture a `/tmp/cat9800.ppm` screendump. Because the `vrnetlab` launcher holds the monitor socket open, release that connection first on an isolated node before running a short Python monitor helper:

```bash
# Release the launcher's monitor client (does not stop the VM)
docker exec clab-cat9800-wlc \
  ss -K dst 127.0.0.1 dport = 4000 >/dev/null 2>&1 || true
```

```python
# console.py — send keystrokes to QEMU monitor and dump VGA screen
import socket, sys, time

s = socket.create_connection(("127.0.0.1", 4000))
s.settimeout(1)
s.recv(4096)

keymap = {
    " ": "spc", "\n": "ret", "-": "minus", "/": "slash", ".": "dot",
    ":": "shift-semicolon", "|": "shift-backslash", "_": "shift-minus",
}

for ch in sys.stdin.read():
    key = f"shift-{ch.lower()}" if ch.isupper() else keymap.get(ch, ch)
    s.sendall(f"sendkey {key}\n".encode())
    time.sleep(0.08)
    try:
        s.recv(16384)
    except TimeoutError:
        pass

time.sleep(2)
s.sendall(b"screendump /tmp/cat9800.ppm\n")
time.sleep(0.5)
s.close()
```

### Failure 2: Lost Management IP (Switchport or DHCP Fallback)

Two issues can leave the controller unreachable after boot:

1. `GigabitEthernet1` defaults to switchport mode until `no switchport` is applied.
2. Even with `no switchport` in the bootstrap ISO, a fresh boot can occasionally leave `GigabitEthernet1` in DHCP mode—causing SSH to respond briefly during startup and then time out.

Restore the static management address (`10.0.0.15/24`) and VRF default route (`10.0.0.2`) through the VGA helper and save the configuration to NVRAM:

```bash
docker cp console.py clab-cat9800-wlc:/tmp/console.py
docker exec -i clab-cat9800-wlc python3 /tmp/console.py <<'EOF'
enable
configure terminal
interface GigabitEthernet1
no switchport
vrf forwarding Mgmt-intf
no ip address dhcp
ip address 10.0.0.15 255.255.255.0
no shutdown
exit
ip route vrf Mgmt-intf 0.0.0.0 0.0.0.0 10.0.0.2
end
write memory
EOF

# Inspect the VGA screenshot locally
docker cp clab-cat9800-wlc:/tmp/cat9800.ppm ./cat9800-console.ppm
```

## Baseline Wireless Configuration and Verification

Once `GigabitEthernet1` is `up/up` at `10.0.0.15`, connect over SSH using the management IP shown by `containerlab inspect` (note that `docker exec ... bash` opens the Linux wrapper shell, not IOS XE) and apply an isolated wireless-management baseline:

```text
configure terminal
 hostname WLC-LAB
 wireless country US
 interface GigabitEthernet2
  no switchport
  description Isolated wireless management for GUI lab
  ip address 192.0.2.1 255.255.255.0
  no shutdown
 exit
 wireless management interface GigabitEthernet2
end
write memory
```

Verify both the CLI state and the WebUI—do not rely on an unauthenticated `HTTP 200` from the login page alone:

```text
WLC-LAB# show version | include Cisco IOS XE Software
WLC-LAB# show ip interface brief
WLC-LAB# show wireless country configured
```

```bash
# Quick HTTPS reachability check (self-signed lab cert)
curl -k --connect-timeout 5 --max-time 15 \
  -o /dev/null -w 'HTTP %{http_code}\n' \
  "https://${LAB_BIND_IP}:8443/"
```

Open `https://<LAB_BIND_IP>:8443` in a browser, log in with `admin` and your lab password, and confirm the dashboard loads (showing the `Ultra Low` VM profile and `0` APs/clients). Always run `write memory` and export your running config before destroying or recreating the container, since runtime state lives inside the container's writable overlay.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md) — Core Containerlab topology syntax, `inspect`, and port publishing.
- [Building Vendor Lab Images with vrnetlab: Cisco IOL and Juniper vJunos-router](04b-building-vendor-images-vrnetlab-iol-vjunos.md) — Standard `vrnetlab` packaging workflows.
- [Wireless LAN Fundamentals](../03-layer-2/06-wireless-lan-fundamentals.md) — 802.11 architecture and controller concepts.

## Additional Resources

- [Cisco Catalyst 9800-CL in Containerlab: Fix a Silent Serial Console and a Lost Management IP (PingLabz)](https://www.pinglabz.com/cisco-9800-cl-containerlab/) — Full original build log, `adapt-launcher.py` script, and troubleshooting walkthrough.
- [Containerlab `generic_vm` documentation](https://containerlab.dev/manual/kinds/generic_vm/) — Using custom QEMU/vrnetlab images with data interfaces (`eth1`, `eth2`, ...).
