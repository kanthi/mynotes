"""Reference generator for the v4 Octavo-native SVG diagram standard.

Usage (from repo root):
    python3 .claude/skills/octavo-books/scripts/gen_v4_showcase.py

Produces the showcase transparent light/dark SVG pairs in:
- books/Kubernetes/images/diagram-k8s-*.svg
- books/NixOS/images/diagram-nixos-dynamic-derivations-incremental.svg
"""
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from svg_builder import write_pair, card, cylinder, group_box, arrow, timeline_bar, FONT_SANS, FONT_MONO

REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "..", ".."))
K8S = os.path.join(REPO_ROOT, "books", "Kubernetes", "images")
NIXOS = os.path.join(REPO_ROOT, "books", "NixOS", "images")


def main() -> None:
    write_pair(
        K8S, "diagram-k8s-architecture-control-plane", 900, 492,
        "Kubernetes Control Plane & Worker Node Architecture",
        "All components communicate strictly through kube-apiserver using declarative watch loops",
        "Kubernetes cluster diagram with kube-apiserver, etcd database cylinder, kube-scheduler, and kube-controller-manager in the control plane connected via animated watch loops to kubelet/CRI and CNI/eBPF on Worker Nodes 1 and 2.",
        lambda pal: [
            group_box(pal, 28, 76, 844, 184, "Control Plane", color="purple", dashed=False),
            card(pal, 50, 114, 240, 108, "kube-apiserver", ("REST API • authn / authz", "Admission webhooks", "Single writer to etcd"), color="purple", icon="shield", pulse=True, led=True),
            arrow(pal, "M 290 168 H 348", color="teal", flow="flow", start_marker=True, label="gRPC", lx=319, ly=154, dot=True, dot_dur="2.2s"),
            cylinder(pal, 350, 114, 152, 108, "etcd", ("Raft consensus", "Cluster state"), color="teal"),
            arrow(pal, "M 548 136 H 292", color="blue", flow="flow-rev", dot=True, dot_dur="2.8s"),
            arrow(pal, "M 548 198 H 292", color="amber", flow="flow-rev", dot=True, dot_dur="3.1s"),
            card(pal, 550, 100, 298, 66, "kube-scheduler", ("Binds unscheduled Pods to Nodes",), color="blue", icon="cpu"),
            card(pal, 550, 178, 298, 66, "kube-controller-manager", ("Reconciles Deployments & Nodes",), color="amber", icon="sync"),

            arrow(pal, "M 170 260 V 280 H 235 V 302", color="green", flow="flow", label="watch / status", lx=295, ly=283, dot=True, dot_dur="2.6s"),
            arrow(pal, "M 170 260 V 280 H 665 V 302", color="green", flow="flow", dot=True, dot_dur="3.2s"),

            group_box(pal, 28, 304, 408, 132, "Worker Node 1", color="green"),
            card(pal, 42, 336, 186, 80, "kubelet + CRI", ("Runs containers", "Reports status"), color="green", icon="server", led=True),
            card(pal, 240, 336, 178, 80, "CNI / eBPF", ("Pod network &", "NetworkPolicy"), color="teal", icon="network"),

            group_box(pal, 464, 304, 408, 132, "Worker Node 2", color="green"),
            card(pal, 478, 336, 186, 80, "kubelet + CRI", ("Runs containers", "Reports status"), color="green", icon="server", led="delay", pulse="delay"),
            card(pal, 676, 336, 178, 80, "CNI / eBPF", ("Pod network &", "NetworkPolicy"), color="teal", icon="network"),
        ],
        footer="Controllers never mutate etcd directly—they watch kube-apiserver and patch status or create child objects idempotently.",
    )

    write_pair(
        K8S, "diagram-k8s-service-dns-packet-path", 900, 370,
        "Kubernetes Service Discovery & Packet Path",
        "Trace every hop: CoreDNS lookup, ClusterIP translation, NetworkPolicy, and CNI delivery",
        "Packet path from Client Pod resolving api.prod via CoreDNS to ClusterIP, translated by eBPF/iptables dataplane through NetworkPolicy and CNI to Ready backend Pods.",
        lambda pal: [
            card(pal, 34, 128, 192, 84, "Client Pod", ("GET http://api.prod", ":8080/health"), color="blue", icon="cube", pulse=True),
            arrow(pal, "M 226 148 H 274 V 114 H 314", color="purple", flow="flow", label="1. DNS", lx=248, ly=126, dot=True, dot_dur="2.0s"),
            card(pal, 316, 76, 240, 74, "CoreDNS", ("api.prod.svc ->", "ClusterIP 10.96.4.12"), color="purple", icon="dns"),
            arrow(pal, "M 226 190 H 314", color="teal", flow="flow", label="2. TCP", lx=270, ly=178, dot=True, dot_dur="2.2s"),
            card(pal, 316, 166, 240, 82, "Dataplane", ("eBPF / iptables DNAT", "-> healthy EndpointSlice"), color="teal", icon="bolt"),
            arrow(pal, "M 556 192 H 614 V 126 H 646", color="green", flow="flow", label="CNI", lx=596, ly=154, dot=True, dot_dur="2.4s"),
            arrow(pal, "M 556 222 H 614 V 256 H 646", color="green", flow="flow-slow", dot=True, dot_dur="2.8s"),
            card(pal, 648, 84, 218, 80, "Pod A  (Ready)", ("10.244.1.15:8080", "Node 1"), color="green", icon="server", led=True, pulse="delay"),
            card(pal, 648, 214, 218, 80, "Pod B  (Ready)", ("10.244.2.28:8080", "Node 2"), color="green", icon="server", led="delay"),
            card(pal, 316, 266, 240, 48, "NetworkPolicy Gate", (), color="rose", icon="shield", title_size=13.0),
        ],
        footer="Debug failures hop by hop: DNS (CoreDNS) -> EndpointSlice populated? -> Dataplane NAT -> NetworkPolicy -> Pod readiness.",
    )

    write_pair(
        K8S, "diagram-k8s-argocd-gitops-flow", 900, 396,
        "Argo CD GitOps Delivery Pipeline",
        "In-cluster rendering and continuous reconciliation from Git to target Kubernetes clusters",
        "Argo CD architecture showing Git repo feeding Repo Server and Application Controller reconciling target Kubernetes clusters with animated data dots.",
        lambda pal: [
            card(pal, 36, 128, 200, 92, "Git Repository", ("Helm / Kustomize", "PR review & audit"), color="blue", icon="git", pulse=True),
            arrow(pal, "M 236 174 H 294", color="purple", flow="flow", label="watch", lx=265, ly=160, dot=True, dot_dur="2.0s"),
            group_box(pal, 296, 78, 296, 194, "Argo CD (In-Cluster)", color="purple", dashed=False),
            card(pal, 316, 112, 256, 64, "Repo Server", ("Renders Helm / Nix / YAML",), color="teal", icon="layers"),
            arrow(pal, "M 444 176 V 196", color="purple", flow="flow", dot=True, dot_dur="1.6s"),
            card(pal, 316, 198, 256, 62, "Application Controller", ("Diffs • Sync • Auto-Prune",), color="purple", icon="sync"),
            arrow(pal, "M 592 229 H 656", color="green", flow="flow", label="apply", lx=624, ly=215, dot=True, dot_dur="2.2s"),
            card(pal, 658, 128, 206, 126, "Target Cluster(s)", ("kube-apiserver", "Synced / Healthy", "Self-heals drift"), color="green", icon="server", led=True, pulse="delay"),
            card(pal, 110, 294, 680, 44, "Separate app source, rendering config, and environment ownership for safe rollouts", (), color="amber", icon="shield", title_size=12.4),
        ],
        footer="Enable sync waves and health checks before turning on automated pruning on stateful production namespaces.",
    )

    write_pair(
        K8S, "diagram-k8s-operator-reconcile-loop", 900, 332,
        "Kubernetes Operator Reconciliation Loop",
        "Level-triggered, idempotent control over Custom Resources and their owned child objects",
        "Operator loop watching a Custom Resource via an Informer Cache, running idempotent Reconcile() to manage owned resources and updating CR .status Conditions.",
        lambda pal: [
            card(pal, 40, 128, 210, 88, "Custom Resource", ("spec: desired state", "status: observed"), color="blue", icon="cube", pulse=True),
            arrow(pal, "M 250 156 H 314", color="blue", flow="flow", label="watch", lx=282, ly=142, dot=True, dot_dur="2.0s"),
            group_box(pal, 316, 78, 276, 192, "Operator / Controller", color="purple", dashed=False),
            card(pal, 336, 112, 236, 62, "Informer Cache", ("Shared list/watch cache",), color="teal", icon="db"),
            arrow(pal, "M 454 174 V 196", color="purple", flow="flow", dot=True, dot_dur="1.5s"),
            card(pal, 336, 198, 236, 60, "Reconcile(ctx, req)", ("Idempotent • level-triggered",), color="purple", icon="sync"),
            arrow(pal, "M 592 224 H 660", color="green", flow="flow", label="apply", lx=626, ly=210, dot=True, dot_dur="2.2s"),
            card(pal, 662, 128, 200, 88, "Managed Objects", ("StatefulSets, Secrets,", "External APIs"), color="green", icon="gear", led=True, pulse="delay"),
            arrow(pal, "M 336 242 H 145 V 218", color="amber", flow="flow-rev", label="patch .status & Conditions", lx=240, ly=258, dot=True, dot_dur="2.8s"),
        ],
        footer="Use Finalizers for safe external cleanup on deletion, and requeue transient errors with exponential backoff.",
    )

    write_pair(
        NIXOS, "diagram-nixos-dynamic-derivations-incremental", 900, 496,
        "Regular vs. Dynamic-Derivation Incremental Kernel Builds",
        "Proportional timeline comparing layer-norm rebuild after editing a single .cu file (10 cores, Nix 2.36)",
        "Proportional Gantt comparison of monolithic 39.6 minute layer-norm rebuild versus Nix 2.36 dynamic derivations with nix-ninja daemon RPC completing in 118 seconds (20x faster) by reusing 57 cached object files.",
        lambda pal: [
            group_box(pal, 28, 74, 844, 114, "Regular Monolithic Build  —  layer-norm  (1-file edit -> full rebuild)", color="rose"),
            f'  <text x="90" y="116" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.2" font-weight="700" fill="{pal["body"]}">Single .drv</text>',
            timeline_bar(pal, 146, 98, 690, 26, "Recompile ALL 58 compilation units + link + checks   (39.6 min)", color="rose", pulse=True),
            f'  <text x="146" y="148" font-family="{FONT_MONO}" font-size="11.0" fill="{pal["muted"]}">0 min</text>',
            f'  <text x="490" y="148" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.0" fill="{pal["muted"]}">20 min</text>',
            f'  <text x="836" y="148" text-anchor="end" font-family="{FONT_MONO}" font-size="11.0" fill="{pal["rose"][0]}" font-weight="700">39.6 min (13h across 20 variants)</text>',

            group_box(pal, 28, 206, 844, 240, "Dynamic Derivations (Nix 2.36 + nix-ninja)  —  layer-norm  (20× faster!)", color="green", dashed=False),
            card(pal, 44, 238, 178, 78, "Pure Eval", ("Never blocks", "Writes plan .drv"), color="blue", icon="check"),
            arrow(pal, "M 222 277 H 262", color="purple", flow="flow", dot=True, dot_dur="1.8s"),
            card(pal, 264, 238, 214, 78, "nix-ninja (RPC)", ("Parses Ninja DAG", "58 .drvs via daemon"), color="purple", icon="bolt", pulse=True, badge="NIX 2.36"),
            arrow(pal, "M 478 264 H 516", color="green", flow="flow", dot=True, dot_dur="1.6s"),
            arrow(pal, "M 478 289 H 516", color="amber", flow="flow", dot=True, dot_dur="1.9s"),
            timeline_bar(pal, 518, 246, 224, 25, "57 unchanged .cu.o (STORE HIT)", color="green"),
            timeline_bar(pal, 518, 278, 134, 25, "ln_fwd_1024.cu.o", color="amber", pulse=True),
            arrow(pal, "M 742 258 H 764 V 274 H 776", color="green", flow="flow"),
            arrow(pal, "M 652 290 H 776", color="amber", flow="flow"),
            card(pal, 778, 238, 76, 78, "Link", (".so",), color="teal"),

            f'  <text x="90" y="364" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.2" font-weight="700" fill="{pal["body"]}">Time scale</text>',
            timeline_bar(pal, 146, 346, 48, 26, "118s", color="green", pulse=True),
            f'  <text x="206" y="364" font-family="{FONT_SANS}" font-size="11.8" font-weight="700" fill="{pal["green"][0]}">1.97 min  —  37.7 min saved / variant  (~40 min for 20 variants)</text>',
            f'  <rect x="146" y="382" width="690" height="4" rx="2" fill="{pal["frame"]}"/>',
            f'  <line x1="836" y1="336" x2="836" y2="392" stroke="{pal["rose"][0]}" stroke-width="1.6" stroke-dasharray="4 3"/>',
            f'  <text x="836" y="408" text-anchor="end" font-family="{FONT_SANS}" font-size="10.8" fill="{pal["rose"][0]}">regular build finishes here (39.6 min)</text>',
        ],
        footer="Enable experimental-features = flakes nix-command dynamic-derivations (Nix >= 2.36) and build .#incremental.redistributable.*",
    )

    print("Showcase v4 SVGs regenerated.")


if __name__ == "__main__":
    main()
