---
title: Service Mesh and Observability
---

# Service Mesh and Observability

Modern Kubernetes networking and telemetry stacks—Cilium eBPF service mesh, Istio Ambient mode, Gateway API, OpenTelemetry Collector, Prometheus, and Grafana—depend on tightly coupled configuration files. A single typo in a `CiliumNetworkPolicy` label selector silently drops production traffic, an invalid PromQL expression prevents an alert rule from loading, and an unvalidated OpenTelemetry processor pipeline crashes collector pods on startup.

By modeling service topology and telemetry rules in Nix, you derive network policies, Gateway API routes, scrape targets, and alert rules from a single typed source of truth and run offline validators (`promtool`, `otelcol-contrib validate`, `kubeconform`) inside `nix flake check` before any configuration reaches a cluster.

## Service Mesh Topology in NixOS and Kubernetes

In 2025–2026 production clusters, eBPF-based meshes (Cilium with Hubble and Gateway API) and sidecarless meshes (Istio Ambient with `ztunnel` and waypoint proxies) have largely replaced per-pod Envoy sidecars for latency-sensitive workloads. Both approaches still require matching Kubernetes custom resources and compatible host kernel settings when nodes run NixOS.

### NixOS Host Prerequisites for eBPF and Cilium

When running Kubernetes nodes on NixOS with Cilium in `kube-proxy`-replacement mode, host-level `rp_filter` and firewall rules must align with eBPF packet redirection:

```nix
{ config, pkgs, ... }:
{
  boot.kernel.sysctl = {
    # Cilium eBPF host routing and DSR require loose or disabled reverse-path filtering
    "net.ipv4.conf.all.rp_filter" = 0;
    "net.ipv4.conf.default.rp_filter" = 0;
    "net.ipv4.ip_forward" = 1;
    "net.ipv6.conf.all.forwarding" = 1;
  };

  # Ensure CNI binaries are reachable at the standard path expected by Cilium agents
  systemd.tmpfiles.rules = [
    "d /opt/cni/bin 0755 root root -"
  ];
}
```

> [!WARNING]
> Enabling strict `rp_filter = 1` on NixOS nodes running Cilium Direct Server Return (DSR) or NodePort eBPF causes the Linux kernel to silently drop asymmetrically routed packets before they reach application sockets.

### Generating `CiliumNetworkPolicy` and `HTTPRoute` from One Registry

Instead of maintaining separate YAML files for L3/L4/L7 network policies and Gateway API routing, define a Nix module that accepts a service descriptor and emits both `CiliumNetworkPolicy` and `HTTPRoute` manifests:

```nix
{ pkgs }:

let
  yamlFormat = pkgs.formats.yaml { };

  mkServiceMeshBundle = { name, namespace, port, hostnames, allowedClientLabels }:
    let
      networkPolicy = yamlFormat.generate "${name}-cnp.yaml" {
        apiVersion = "cilium.io/v2";
        kind = "CiliumNetworkPolicy";
        metadata = {
          name = "${name}-ingress";
          inherit namespace;
        };
        spec = {
          endpointSelector.matchLabels."app.kubernetes.io/name" = name;
          ingress = [{
            fromEndpoints = map (lbl: { matchLabels = lbl; }) allowedClientLabels;
            toPorts = [{
              ports = [{
                port = toString port;
                protocol = "TCP";
              }];
            }];
          }];
        };
      };

      httpRoute = yamlFormat.generate "${name}-route.yaml" {
        apiVersion = "gateway.networking.k8s.io/v1";
        kind = "HTTPRoute";
        metadata = {
          inherit name namespace;
        };
        spec = {
          parentRefs = [{
            name = "external-gateway";
            namespace = "gateway-system";
          }];
          inherit hostnames;
          rules = [{
            matches = [{ path = { type = "PathPrefix"; value = "/"; }; }];
            backendRefs = [{ inherit name port; }];
          }];
        };
      };
    in
    pkgs.runCommand "${name}-mesh-bundle" { } ''
      mkdir -p "$out"
      cp ${networkPolicy} "$out/network-policy.yaml"
      cp ${httpRoute} "$out/http-route.yaml"
    '';
in
mkServiceMeshBundle {
  name = "checkout";
  namespace = "storefront";
  port = 8080;
  hostnames = [ "checkout.example.com" ];
  allowedClientLabels = [
    { "app.kubernetes.io/name" = "api-gateway"; }
    { "reserved" = "ingress"; }
  ];
}
```

## Validating OpenTelemetry Collector Pipelines at Build Time

OpenTelemetry Collector (`otelcol-contrib`) configurations routinely fail in production due to typoed processor names, missing exporter references in `service.pipelines`, or deprecated receiver fields. You can validate the generated collector YAML inside a Nix check derivation using `pkgs.opentelemetry-collector-contrib`:

```nix
{ pkgs }:

let
  yamlFormat = pkgs.formats.yaml { };

  otelConfig = yamlFormat.generate "otel-collector-config.yaml" {
    receivers.otlp.protocols = {
      grpc.endpoint = "0.0.0.0:4317";
      http.endpoint = "0.0.0.0:4318";
    };

    processors = {
      memory_limiter = {
        check_interval = "1s";
        limit_mib = 512;
        spike_limit_mib = 128;
      };
      batch = {
        timeout = "5s";
        send_batch_size = 1024;
      };
      # Drop high-cardinality query parameters from HTTP span attributes
      transform.trace_statements = [{
        context = "span";
        statements = [
          ''replace_pattern(attributes["url.full"], "\\?.*$", "")''
        ];
      }];
    };

    exporters.otlp = {
      endpoint = "tempo.observability.svc.cluster.local:4317";
      tls.insecure = false;
    };

    service.pipelines.traces = {
      receivers = [ "otlp" ];
      processors = [ "memory_limiter" "transform" "batch" ];
      exporters = [ "otlp" ];
    };
  };
in
{
  config = otelConfig;

  check = pkgs.runCommand "validate-otel-config" {
    nativeBuildInputs = [ pkgs.opentelemetry-collector-contrib ];
  } ''
    otelcol-contrib validate --config=${otelConfig}
    touch "$out"
  '';
}
```

If a processor is declared under `processors` but misspelled in `service.pipelines.traces.processors`, `nix flake check` fails immediately during the build rather than crashing the DaemonSet in staging.

## Unit-Testing Prometheus Rules with `promtool`

Prometheus alerting and recording rules can be both syntax-checked and behaviorally unit-tested inside Nix using `pkgs.prometheus` (`promtool check rules` and `promtool test rules`). Defining unit tests alongside alert rules guarantees that burn-rate thresholds and `for:` durations behave as intended before deployment.

```nix
{ pkgs }:

let
  yamlFormat = pkgs.formats.yaml { };

  alertRules = yamlFormat.generate "slo-alerts.yaml" {
    groups = [{
      name = "checkout-slo";
      rules = [{
        alert = "CheckoutHighErrorRate";
        expr = ''
          sum(rate(http_requests_total{service="checkout",status=~"5.."}[5m]))
          /
          sum(rate(http_requests_total{service="checkout"}[5m])) > 0.05
        '';
        "for" = "5m";
        labels.severity = "page";
        annotations.summary = "Checkout 5xx error ratio exceeded 5% for 5 minutes";
      }];
    }];
  };

  ruleTests = yamlFormat.generate "slo-alerts-test.yaml" {
    rule_files = [ "${alertRules}" ];
    evaluation_interval = "1m";
    tests = [{
      interval = "1m";
      input_series = [
        {
          series = ''http_requests_total{service="checkout",status="200"}'';
          values = "0+90x15";
        }
        {
          series = ''http_requests_total{service="checkout",status="500"}'';
          values = "0+10x15";
        }
      ];
      alert_rule_test = [{
        eval_time = "10m";
        alertname = "CheckoutHighErrorRate";
        exp_alerts = [{
          exp_labels = {
            severity = "page";
          };
          exp_annotations = {
            summary = "Checkout 5xx error ratio exceeded 5% for 5 minutes";
          };
        }];
      }];
    }];
  };
in
pkgs.runCommand "test-prometheus-rules" {
  nativeBuildInputs = [ pkgs.prometheus ];
} ''
  promtool check rules ${alertRules}
  promtool test rules ${ruleTests}
  touch "$out"
''
```

> [!TIP]
> Embed `alertRules` into a Kubernetes `PrometheusRule` CRD only after `promtool test rules` passes in `checks`. Wrapping the same `alertRules` attribute set into both the `promtool` test and the `PrometheusRule` manifest eliminates any divergence between tested and deployed PromQL.

## Packaging Grafana Dashboards Deterministically

Grafana dashboards stored as hand-edited JSON blobs in Git are hard to review and prone to broken panel IDs. Generating dashboards from Nix (or compiling `grafonnet` with `pkgs.jsonnet` inside a Nix derivation) lets you mount them via sidecar-watched `ConfigMap`s with deterministic hashes:

```nix
dashboardConfigMap = yamlFormat.generate "checkout-dashboard-cm.yaml" {
  apiVersion = "v1";
  kind = "ConfigMap";
  metadata = {
    name = "checkout-slo-dashboard";
    namespace = "observability";
    labels.grafana_dashboard = "1";
  };
  data."checkout-slo.json" = builtins.readFile compiledDashboardJson;
};
```

## Failure Modes and Mitigations

### High-Cardinality Metric Explosions in Mesh Telemetry

Service meshes emit per-request metrics for every source-destination workload pair. Enabling unaggregated HTTP path or pod-UID labels in Hubble, Envoy, or OpenTelemetry metrics rapidly exhausts Prometheus TSDB memory.

- **Fix**: Enforce a Nix-validated `metric_relabel_configs` or OpenTelemetry `transform` processor that drops `pod`, `uid`, and raw `url.path` labels before export, retaining only bounded `route` templates and `service` names.

### CNI Binary Path Conflicts on NixOS Nodes

Managed Kubernetes installers and CNI DaemonSets (Cilium, Istio CNI) default to writing binaries to `/opt/cni/bin` and reading `/etc/cni/net.d`. On NixOS, non-standard CNI paths in `services.kubernetes` can prevent pods from scheduling with `FailedCreatePodSandBox`.

- **Fix**: Configure the CNI Helm values (`cni.binPath`, `cni.confPath`) explicitly to match your kubelet `--cni-bin-dir` and `--cni-conf-dir` flags, and assert their equality in your NixOS host module.

### Silent Alert Rule Failures on Relabelled Metrics

If a `ServiceMonitor` relabels `job` or drops `service`, `promtool check rules` still passes syntax checks while alerts silently stop firing in production.

- **Fix**: Pair `promtool test rules` with the exact label sets emitted by your Nix-generated `ServiceMonitor` and `otel-collector` configs so label renames break the Nix check immediately.

## Related Topics

- [Kubernetes Manifests as Nix Modules](02-kubernetes-manifests-as-modules.md) for structuring custom resource modules.
- [Helm Charts Generated from Nix](03-helm-charts-from-nix.md) for rendering `cilium` and `kube-prometheus-stack` charts offline.
- [GitOps with Argo CD and Flux](04-gitops-argo-flux.md) for delivering validated mesh and observability manifests to clusters.
