---
title: "Packet Captures in Containerlab and netlab"
---

# Packet Captures in Containerlab and `netlab`

When a BGP session stalls or an EVPN MAC move behaves unexpectedly, CLI counters only tell half the story—you need to see the actual frames on the wire. Containerlab and `netlab` expose every lab node inside its own Linux network namespace, which lets you capture traffic from the lab host **without** installing `tcpdump` or extra tools inside vendor NOS containers.

## Choosing a Capture Method

| Method | Best For | Multi-Link `pcapng` | Requires Extra Stack | Captures Management Interface |
| :--- | :--- | :--- | :--- | :--- |
| **`containerlab capture` (`v0.83.0+`)** | Multi-link captures, timed/bounded pcaps, SSH-piped live Wireshark | Yes (time-ordered, interface-tagged) | No (built into `containerlab`) | No (lab links only) |
| **`ip netns exec ... tcpdump`** | Instant terminal triage on a single link | No | No | Yes |
| **Edgeshark + Wireshark** | Point-and-click browser capture into local Wireshark | Per-interface launch | Yes (Edgeshark Compose + `extcap`) | Yes |
| **VS Code Containerlab Extension** | Integrated capture while editing topologies over Remote-SSH | Per-interface launch | Yes (VS Code + Remote-SSH) | Yes |

## Method 1: Built-In `containerlab capture` (`v0.83.0+`)

Modern Containerlab releases (`0.83.0+`; upgrade via `sudo containerlab version upgrade`) include a native `capture` subcommand that taps one or more lab links directly inside each node's network namespace and writes a single time-ordered `pcapng` file. Wireshark preserves the source interface metadata (such as `leaf1:eth1`) on every captured frame.

### List Capturable Lab Links

Run `--list` from the directory containing your `clab.yml`:

```bash
sudo containerlab capture -t clab.yml --list
```

```text
╭───────┬───────────┬───────┬───────────┬────────────────╮
│ Node  │ Interface │ Alias │ Peer Node │ Peer Interface │
├───────┼───────────┼───────┼───────────┼────────────────┤
│ leaf1 │ eth1      │ N/A   │ spine1    │ eth1           │
│       │ eth2      │ N/A   │ spine2    │ eth1           │
│       │ eth3      │ N/A   │ host1     │ eth1           │
╰───────┴───────────┴───────┴───────────┴────────────────╯
```

### Multi-Link, Timed, and Live-Streamed Captures

Capture across multiple nodes and interfaces into one `pcapng`:

```bash
# Capture two links simultaneously into one time-ordered pcapng
sudo containerlab capture -t clab.yml \
  --target leaf1:eth1 \
  --target leaf3:eth1 \
  -w mac-mobility.pcapng

# Capture multiple interfaces on one node with duration and packet limits
sudo containerlab capture -t clab.yml \
  --target leaf1:eth1,eth2 \
  --duration 30s \
  --packet-limit 100 \
  -w leaf1-sample.pcapng
```

To watch traffic live in Wireshark on your laptop while the lab runs on a remote Linux server, write to stdout (`-w -`) and pipe over SSH:

```bash
ssh labuser@lab-host \
  "sudo containerlab capture -t ~/lab/clab.yml --target leaf1:eth1 -w -" \
  | wireshark -k -i -
```

> [!NOTE]
> Live SSH piping requires passwordless `sudo` for `containerlab` on the lab host and `wireshark` on your local `PATH`. `containerlab capture` requires root and only captures data-plane lab links—use `ip netns exec` if you need to inspect `eth0` management traffic.

## Method 2: Direct Namespace `tcpdump`

Every Containerlab node runs in a named Linux network namespace matching its container name (check `docker ps` or `containerlab inspect`). Execute `tcpdump` directly inside that namespace from the host:

```bash
# Capture unbuffered, numeric packets on eth2 inside node clab-bgp-p1
sudo ip netns exec clab-bgp-p1 tcpdump -nni eth2

# Write a pcap file for offline inspection with a BPF filter
sudo ip netns exec clab-bgp-p1 tcpdump -nni eth2 -w /tmp/bgp.pcap 'tcp port 179'
```

Remember to map NOS interface names to Linux container interfaces (for example, `Ethernet0/2` on Cisco IOL typically maps to `eth2` inside the container namespace).

## Method 3: Edgeshark Web UI and Local Wireshark

[Edgeshark](https://github.com/siemens/edgeshark) provides a web UI on port `5001` (`https://<lab-host>:5001`) that lists every container and interface on the host and launches live Wireshark captures via `packetflix://` URLs.

Deploy Edgeshark on the Containerlab host:

```bash
curl -sL \
  https://github.com/siemens/edgeshark/raw/main/deployments/wget/docker-compose.yaml \
  | DOCKER_DEFAULT_PLATFORM= docker compose -f - up -d
```

On a macOS workstation, two one-time steps wire `packetflix://` links to native Wireshark:

1. Install the `packetflix-handler.app` URL scheme handler into `/Applications`.
2. Download the Darwin build of Siemens' `cshargextcap` external capture plugin (`github.com/siemens/cshargextcap/releases`) and copy it into `/Applications/Wireshark.app/Contents/MacOS/extcap/`.

> [!TIP]
> Major macOS or Wireshark application upgrades can wipe custom binaries inside `/Applications/Wireshark.app/Contents/MacOS/extcap/`. If clicking the Edgeshark fin icon stops launching captures after an OS or Wireshark update, re-copy `cshargextcap` into `extcap/`.

## Method 4: Containerlab VS Code Extension

When editing topologies on a remote Linux lab host via **VS Code Remote-SSH**, the official Containerlab extension auto-discovers `.clab.yml` files, lists running nodes and links in the sidebar, and starts an embedded Wireshark capture when you click the fin icon next to any interface. Save captures into a `/pcaps` directory next to `clab.yml` and pull them locally with `scp` if you need to archive them.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md) — Core Containerlab lifecycle and topology wiring.
- [Containerlab Inspect, Graph, SSH and Inventory](03e-containerlab-inspect-graph-ssh.md) — Discovering container names and interface mappings.
- [Seeing Packets and Sockets: ss, tcpdump and mtr](../06-security-operations/05-ss-tcpdump-mtr.md) — BPF filter syntax and packet analysis techniques.

## Additional Resources

- [How to Take Packet Captures in ContainerLab/Netlab? (Packetswitch)](https://www.packetswitch.co.uk/how-to-take-packet-captures-in-containerlab-netlab/) — Original walkthrough including `containerlab capture` (`v0.83.0`), Edgeshark, and VS Code workflows.
- [Containerlab Wireshark & Packet Capture Manual](https://containerlab.dev/manual/wireshark/) — Official reference for `edgeshark` and `containerlab capture`.
