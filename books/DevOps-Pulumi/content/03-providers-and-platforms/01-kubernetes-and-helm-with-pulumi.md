---
title: Kubernetes and Helm with Pulumi
---

# Kubernetes and Helm with Pulumi

Teams often manage cloud infrastructure with Terraform or CloudFormation, then drop into bash scripts wrapping `kubectl apply`, `helm upgrade`, and `jq` to wire cluster outputs into workloads. That split forces brittle handoffs: cluster endpoints must be copied into external YAML files, `kubectl` returns before Pods actually become ready, and Helm templates remain untyped strings until runtime. **Pulumi Kubernetes (`pulumi-kubernetes`)** brings the full Kubernetes API, Helm charts, and raw YAML manifests into the same typed dependency graph as your cloud infrastructure.

![pulumi-kubernetes architecture showing Python typed resources, Helm charts, and ConfigGroup processed via Server-Side Apply and readiness await logic against the Kubernetes API server.](../../images/diagram-pulumi-kubernetes.svg)

## Why `pulumi-kubernetes` beats bash + `kubectl`

| Capability | `kubectl` + Helm bash scripts | `pulumi-kubernetes` |
| :--- | :--- | :--- |
| **Schema validation** | Discovered on apply against API server | Typed Python classes checked in your IDE and linter |
| **Cloud-to-cluster wiring** | Export env vars, `sed`/envsubst into YAML | Pass `Output[str]` (RDS host, OIDC role ARN) straight into `ConfigMap` / `Secret` |
| **Readiness checks** | Returns immediately unless `--wait` scripted manually | Built-in **await logic** watches Deployments, Services, and Jobs until healthy |
| **Field ownership** | Client-side last-applied annotation conflicts | Native **Server-Side Apply (SSA)** with `fieldManager` conflict handling |
| **Rollbacks & diffs** | Separate Helm state vs raw manifests | Unified `pulumi preview --diff` across cloud and Kubernetes resources |

## Server-Side Apply (SSA) and explicit `k8s.Provider`

Always instantiate an explicit `k8s.Provider` with `enable_server_side_apply=True` (enabled by default in `pulumi-kubernetes` v4+, and explicit here for clarity) and wire it to your cluster's `kubeconfig` output:

```python
import pulumi
import pulumi_kubernetes as k8s

cluster_stack = pulumi.StackReference("acme/platform-eks/prod")

k8s_provider = k8s.Provider(
    "prod-k8s",
    kubeconfig=cluster_stack.require_output("kubeconfig"),
    enable_server_side_apply=True,
    suppress_helm_hook_warnings=True,
)
```

With **Server-Side Apply**:
- Pulumi sends only the fields your program declares, rather than overwriting annotations or status fields managed by horizontal pod autoscalers (HPA), Istio sidecar injectors, or cluster controllers.
- Multiple controllers can co-own different fields of the same Kubernetes object without fighting over `kubectl.kubernetes.io/last-applied-configuration`.
- To adopt and patch an existing cluster resource (such as `coredns` or `kube-proxy` ConfigMaps), declare the fields you manage under SSA without recreating the resource.

## Deploying workloads with typed resources and readiness await

Unlike `kubectl apply`, Pulumi waits for a `Deployment` rollout to reach `Available` and for a `LoadBalancer` `Service` to receive an external ingress address before resolving downstream outputs:

```python
import pulumi
import pulumi_kubernetes as k8s

ns = k8s.core.v1.Namespace(
    "billing-ns",
    metadata=k8s.meta.v1.ObjectMetaArgs(name="billing"),
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)

app_labels = {"app.kubernetes.io/name": "billing-api"}

deployment = k8s.apps.v1.Deployment(
    "billing-api",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="billing-api",
        namespace=ns.metadata.name,
        labels=app_labels,
    ),
    spec=k8s.apps.v1.DeploymentSpecArgs(
        replicas=3,
        selector=k8s.meta.v1.LabelSelectorArgs(match_labels=app_labels),
        template=k8s.core.v1.PodTemplateSpecArgs(
            metadata=k8s.meta.v1.ObjectMetaArgs(labels=app_labels),
            spec=k8s.core.v1.PodSpecArgs(
                containers=[
                    k8s.core.v1.ContainerArgs(
                        name="api",
                        image="ghcr.io/acme/billing-api:1.4.2",
                        ports=[k8s.core.v1.ContainerPortArgs(container_port=8080)],
                        security_context=k8s.core.v1.SecurityContextArgs(
                            run_as_non_root=True,
                            allow_privilege_escalation=False,
                        ),
                    )
                ]
            ),
        ),
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)

service = k8s.core.v1.Service(
    "billing-svc",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="billing-api",
        namespace=ns.metadata.name,
    ),
    spec=k8s.core.v1.ServiceSpecArgs(
        type="ClusterIP",
        selector=app_labels,
        ports=[k8s.core.v1.ServicePortArgs(port=80, target_port=8080)],
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider, depends_on=[deployment]),
)

pulumi.export("service_cluster_ip", service.spec.cluster_ip)
```

> [!TIP]
> **Skipping await when a resource intentionally starts unready**
>
> If you deploy a `Job` or an `Ingress` before DNS/controllers are active, add `"pulumi.com/skipAwait": "true"` under `metadata.annotations` so Pulumi registers the resource without blocking `pulumi up` until timeout.

## Deploying Helm charts: `helm.v3.Release` vs. `helm.v4.Chart`

Pulumi offers two complementary Helm models depending on whether you want **Helm-native release lifecycle** or **full Pulumi graph visibility**:

| Dimension | `k8s.helm.v3.Release` | `k8s.helm.v4.Chart` (and `v3.Chart`) |
| :--- | :--- | :--- |
| **Execution mechanism** | Invokes Helm SDK to install/upgrade a release | Renders templates locally (`helm template`) into Pulumi resources |
| **`helm list` compatibility** | Visible to `helm list` & `helm rollback` in cluster | Managed purely as individual Pulumi K8s resources |
| **Helm lifecycle hooks** | Full support (`pre-install`, `post-upgrade`) | Converted to regular manifests (hooks lose ordering) |
| **Fine-grained diffs & `transforms`** | Diffs `values` map only | Diffs every rendered Deployment/RBAC manifest + supports `transforms` |
| **Best fit** | Off-the-shelf add-ons (`ingress-nginx`, `cert-manager`, `argo-cd`) | Internal charts where you want per-resource CrossGuard checks & transforms |

```python
ingress = k8s.helm.v3.Release(
    "ingress-nginx",
    chart="ingress-nginx",
    version="4.11.3",
    namespace="ingress-nginx",
    create_namespace=True,
    repository_opts=k8s.helm.v3.RepositoryOptsArgs(
        repo="https://kubernetes.github.io/ingress-nginx",
    ),
    values={
        "controller": {
            "replicaCount": 2,
            "service": {"type": "LoadBalancer"},
        }
    },
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)
```

## Importing existing YAML with `k8s.yaml.v2.ConfigGroup`

When migrating legacy manifests or third-party vendor bundles (like CRD + operator YAML files), use `k8s.yaml.v2.ConfigGroup` or `ConfigFile` rather than rewriting hundreds of lines of boilerplate by hand. Pair it with `transforms` to enforce team standards across every manifest in the bundle:

```python
def enforce_team_labels(args: pulumi.ResourceTransformArgs):
    props = dict(args.props)
    metadata = dict(props.get("metadata") or {})
    labels = dict(metadata.get("labels") or {})
    labels["managed-by"] = "pulumi"
    labels["cost-center"] = "platform"
    metadata["labels"] = labels
    props["metadata"] = metadata
    return pulumi.ResourceTransformResult(props=props, opts=args.opts)


vendor_bundle = k8s.yaml.v2.ConfigGroup(
    "metrics-bundle",
    files=["manifests/*.yaml"],
    opts=pulumi.ResourceOptions(
        provider=k8s_provider,
        transforms=[enforce_team_labels],
    ),
)
```

## Hands-on lab: render Kubernetes manifests and unit-test invariants offline

You do **not** need a live Kubernetes cluster (or Docker/Kind) to test `pulumi-kubernetes` programs. `k8s.Provider` supports `render_yaml_to_directory`, which emits the exact Kubernetes YAML manifests to disk, and `pulumi.runtime.Mocks` lets you assert security policies in `pytest` in milliseconds.

### Step 1: Set up the lab environment

```bash
pulumi login --local
mkdir -p ~/pulumi-labs/12-kubernetes && cd ~/pulumi-labs/12-kubernetes
pulumi new python --name k8s-lab --description "Kubernetes render & mock lab" --stack dev --yes
./venv/bin/pip install "pulumi-kubernetes>=4.18" pytest
```

### Step 2: Author `app.py` and `__main__.py`

Create `app.py` containing a reusable `WorkloadComponent` that renders a `Namespace`, hardened `Deployment`, and `Service` via an explicit `k8s.Provider`:

```python
"""app.py — Reusable Kubernetes workload component."""
import pulumi
import pulumi_kubernetes as k8s


class WebService(pulumi.ComponentResource):
    def __init__(
        self,
        name: str,
        image: str,
        replicas: int = 2,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("acme:k8s:WebService", name, None, opts)
        child_opts = pulumi.ResourceOptions(parent=self)
        labels = {"app.kubernetes.io/name": name}

        self.ns = k8s.core.v1.Namespace(
            f"{name}-ns",
            metadata=k8s.meta.v1.ObjectMetaArgs(name=name),
            opts=child_opts,
        )
        self.deployment = k8s.apps.v1.Deployment(
            f"{name}-deploy",
            metadata=k8s.meta.v1.ObjectMetaArgs(
                name=name,
                namespace=name,
                labels=labels,
            ),
            spec=k8s.apps.v1.DeploymentSpecArgs(
                replicas=replicas,
                selector=k8s.meta.v1.LabelSelectorArgs(match_labels=labels),
                template=k8s.core.v1.PodTemplateSpecArgs(
                    metadata=k8s.meta.v1.ObjectMetaArgs(labels=labels),
                    spec=k8s.core.v1.PodSpecArgs(
                        containers=[
                            k8s.core.v1.ContainerArgs(
                                name=name,
                                image=image,
                                ports=[k8s.core.v1.ContainerPortArgs(container_port=8080)],
                                security_context=k8s.core.v1.SecurityContextArgs(
                                    run_as_non_root=True,
                                    allow_privilege_escalation=False,
                                ),
                            )
                        ]
                    ),
                ),
            ),
            opts=child_opts,
        )
        self.register_outputs({"namespace": self.ns.metadata.name})
```

Wire `app.py` into `__main__.py` using `render_yaml_to_directory="rendered-manifests"` so `pulumi up` writes YAML locally without contacting an API server:

```python
import pulumi
import pulumi_kubernetes as k8s
from app import WebService

render_provider = k8s.Provider(
    "yaml-renderer",
    render_yaml_to_directory="rendered-manifests",
    enable_server_side_apply=True,
)

svc = WebService(
    "payments",
    image="ghcr.io/acme/payments:2.1.0",
    replicas=3,
    opts=pulumi.ResourceOptions(providers=[render_provider]),
)
```

### Step 3: Render manifests and run unit tests

```bash
pulumi up --yes
ls -la rendered-manifests/1-manifest/
cat rendered-manifests/1-manifest/*.yaml
```

Now add `test_app.py` to assert `run_as_non_root=True` and replica count in memory using `pulumi.runtime.Mocks`:

```python
import asyncio
import pulumi

asyncio.set_event_loop(asyncio.new_event_loop())


class K8sMocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        return [f"{args.name}-id", dict(args.inputs)]

    def call(self, args: pulumi.runtime.MockCallArgs):
        return {}


pulumi.runtime.set_mocks(K8sMocks(), preview=False)

from app import WebService  # noqa: E402


@pulumi.runtime.test
def test_deployment_enforces_non_root_and_replicas():
    svc = WebService("orders", image="ghcr.io/acme/orders:1.0.0", replicas=2)

    def verify(spec):
        assert spec["replicas"] == 2
        container = spec["template"]["spec"]["containers"][0]
        sec = container["security_context"]
        assert sec["run_as_non_root"] is True
        assert sec["allow_privilege_escalation"] is False

    return svc.deployment.spec.apply(verify)
```

```bash
./venv/bin/python -m pytest -q test_app.py
```

### Step 4: Clean up

```bash
pulumi destroy --yes
pulumi stack rm dev --yes
```

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Using `providers=[...]` vs `provider=...` on `ComponentResource` | `provider=` (singular) does not propagate to child resources on a component | Always pass `providers=[k8s_provider]` on a `ComponentResource` |
| Putting an `Ingress` and `Deployment` in one stack without `depends_on` or readiness | External traffic routes before pods or CRDs exist | Rely on Pulumi await logic and explicit `depends_on` for CRD -> CR ordering |
| Managing CRD custom resources with `ConfigGroup` alongside CRD installation in race | Custom resource fails validation because CRD is not registered yet | Install CRDs in an earlier resource/stack or add `depends_on=[crd_release]` |
| Disabling Server-Side Apply on HPA-managed Deployments | Pulumi overwrites HPA `spec.replicas` on every run | Keep `enable_server_side_apply=True` and omit or ignore `replicas` when HPA owns scaling |

## Summary

- `pulumi-kubernetes` unites cluster resources, Helm charts, and raw YAML into a single typed dependency graph with real readiness await checks.
- Enable **Server-Side Apply** (`enable_server_side_apply=True`) to avoid field-ownership conflicts with cluster controllers.
- Choose `helm.v3.Release` for Helm-native release lifecycle and hooks; choose `helm.v4.Chart` or `yaml.v2.ConfigGroup` when you need per-resource diffs, transforms, and CrossGuard checks.
- Use `render_yaml_to_directory` and `pulumi.runtime.Mocks` to validate manifests and security contexts offline.

## Sources

- [Pulumi Kubernetes Provider](https://www.pulumi.com/registry/packages/kubernetes/)
- [Server-Side Apply in Pulumi Kubernetes](https://www.pulumi.com/docs/iac/clouds/kubernetes/guides/server-side-apply/)
- [Helm Charts & Releases](https://www.pulumi.com/docs/iac/clouds/kubernetes/guides/helm/)
- [YAML ConfigGroup v2](https://www.pulumi.com/registry/packages/kubernetes/api-docs/yaml/v2/configgroup/)
