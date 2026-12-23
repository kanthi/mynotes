---
title: "netlab-ui: Visual Topology Editor, Lenses, and Fault Testing for netlab"
---

# `netlab-ui`: Visual Topology Editor, Lenses, and Fault Testing for `netlab`

`netlab` excels at turning compact YAML topologies into multi-vendor Containerlab and libvirt labs, but iterating on larger topologies, inspecting live routing overlays, injecting link faults, and tracking running-config drift still means juggling several terminal windows. **[netlab-ui](https://github.com/Muddyblack/netlab-ui)** (Apache-2.0) layers a browser-based topology editor and operations console on top of your host-installed `netlab` and `containerlab`, combining the `srl-labs/containerlab-app` (`clab-ui`) canvas with `netlab`-aware editors, validation, monitoring, and drift diffing.

## Architecture and Provider Model

`netlab-ui` does **not** bundle its own isolated copy of `netlab` or `containerlab`. Instead, the UI container binds directly to the `netlab` binary and `containerlab` installation already on your lab host:

- **Supported providers**: Containerlab containers, `libvirt` virtual machines, and external devices (available UI capabilities vary by provider).
- **Canvas & lifecycle split**: The interactive graph canvas builds on `clab-ui`, while node/module configuration, YAML generation previews, `netlab up`/`down`/`validate`, and report rendering are implemented directly against `netlab`.
- **Packaging**: Available as a lightweight Docker Compose web app (`http://localhost:8000`), a source checkout (Python backend + TypeScript frontend), or an Electron desktop wrapper.

### Quick Start with Docker Compose

From a `netlab-ui` checkout on a host where `netlab` and `containerlab` are already installed:

```bash
NETLAB_BIN=$(command -v netlab) \
CLAB_DIR=$(dirname "$(command -v containerlab)") \
docker compose up -d
```

Open `http://localhost:8000`. Lab definitions live in `./labs` on the host, so every visual edit stays plain `netlab` YAML that you can version-control in Git or run from the CLI.

## Visual Authoring and Lifecycle Control

- **Bidirectional canvas & YAML editing**: Draw nodes and links directly on the canvas (using `netlab`'s interface naming), edit device types, modules, and custom configs in the side panel, and preview the exact device configuration `netlab` will generate before deploying.
- **In-place plugin browser**: Browse available `netlab` plugins, toggle them per lab, inspect which lifecycle hooks they attach to, and read each plugin's documentation inline.
- **Live deployment & cleanup**: Click **Deploy** to stream `netlab up` output as Containerlab starts containers and Ansible configures nodes. The **Running Labs** dialog tracks every active lab on the host with one-click **Shut down**, **Force cleanup**, and **Forget record** actions for stale state.
- **Command palette (`Ctrl+P`)**: Search across labs, node names, IP addresses, AS numbers, and actions, spotlighting matches directly on the topology canvas.

## Operating, Visualizing, and Breaking Running Labs

### Lenses: One Topology, Multiple Views

Rather than keeping static diagrams next to a live lab, `netlab-ui` switches the canvas between live **lenses** over the same running topology:

| Lens | What It Surfaces on the Canvas |
| :--- | :--- |
| **Physical cabling** | Node-to-node links and `netlab` interface names |
| **Addressing** | Assigned link subnets and loopback/interface IPs |
| **Routing** | Active OSPF adjacencies and iBGP/eBGP sessions drawn over links |
| **Services & Paths** | Overlay/service bindings and end-to-end paths |
| **Live traffic** | Active link utilization and down/degraded link flags |

### Shells, Multi-Node Commands, and Reports

- **Browser terminals**: Open an interactive device CLI or Linux shell on any node (equivalent to `netlab connect`).
- **Run on nodes**: Send a single command across a group of nodes and inspect collapsible per-node outputs (`show` commands automatically route to each device's NOS CLI).
- **Interactive reports**: View `netlab`'s addressing, BGP, OSPF, and wiring reports as searchable tables, rendered HTML, or downloadable plain text.

### Fault Injection, Validation, and Config Drift

`netlab-ui` pairs operational testing with state verification directly from the canvas:

1. **Link fault injection**: From any link's context menu, bring the link down or inject latency and packet loss, then watch the routing and traffic lenses react in real time.
2. **Automated fault tests**: Run the lab's `netlab validate` suite, trigger a scripted link failure, verify that the fabric still passes validation while degraded and after recovery, and get a pass/fail verdict.
3. **Running-config drift**: Snapshot every node's running configuration, make manual CLI changes during troubleshooting, and inspect a per-device diff showing exactly what drifted from the baseline.
4. **Integrated monitoring & Grafana**: Enable the bundled `netlab` monitoring plugin (also usable standalone without the UI) to compare live node, BGP, and OSPF state against expected topology intent, complete with per-link/per-protocol metrics and embedded Grafana dashboards across FRR and commercial vendors.

### AI Agent and MCP Integration

`netlab-ui` can connect local AI coding agents (such as Claude Code, Codex, Copilot, Kiro, or any MCP-compatible client) to a running lab. Rather than mutating topologies blindly, agent proposals render directly on the canvas as a visual diff with explicit **Apply** and **Reject** controls.

## Related Chapters

- [Netlab Fundamentals](03b-netlab-fundamentals.md) — Core `netlab` YAML syntax, providers, and multi-vendor workflows.
- [netlab Modules, Provisioning and Validation](03f-netlab-modules-provision-validate.md) — Writing `netlab validate` tests and automated provisioning steps.
- [Containerlab Inspect, Graph, SSH and Inventory](03e-containerlab-inspect-graph-ssh.md) — CLI inspection and graph generation in Containerlab.
- [Building Vendor Lab Images with vrnetlab: Cisco IOL and Juniper vJunos-router](04b-building-vendor-images-vrnetlab-iol-vjunos.md) — Packaging commercial images for use in `netlab` and `netlab-ui`.

## Additional Resources

- [Muddyblack/netlab-ui on GitHub](https://github.com/Muddyblack/netlab-ui) — Source repository, Docker Compose setup, monitoring plugin, and documentation.
- [netlab-ui Documentation](https://muddyblack.github.io/netlab-ui/) — Feature reference, multi-user container flags, and architecture guide.
