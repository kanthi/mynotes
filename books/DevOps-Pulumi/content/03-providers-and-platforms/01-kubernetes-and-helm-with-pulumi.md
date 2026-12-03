---
title: Kubernetes and Helm with Pulumi
---

# Kubernetes and Helm with Pulumi

Deploying to Kubernetes with Pulumi replaces brittle template pipelines and blind `kubectl apply` loops with a typed resource graph that reconciles directly against the Kubernetes API server. Every Deployment, Service, CustomResource, and Helm chart participates in the same dependency DAG as the underlying cloud network and cluster, so Pulumi can create an EKS, GKE, or AKS cluster, wait for its control plane, wire an explicit provider from the resulting `kubeconfig`, and roll out workloads in a single `pulumi up`.

![pulumi-kubernetes architecture showing typed resources, Helm releases, and ConfigGroups reconciled via Server-Side Apply and readiness await logic.](../../images/diagram-pulumi-kubernetes.svg)

## How `pulumi-kubernetes` Reconciles Cluster State

The `pulumi-kubernetes` provider embeds the Kubernetes OpenAPI specification to expose strongly typed SDK classes (`core.v1.Namespace`, `apps.v1.Deployment`, `networking.k8s.io.v1.Ingress`) and communicates directly with the API server over HTTPS—no local `kubectl` binary is required for normal CRUD operations.

During `pulumi preview` and `pulumi up`, the provider compares three views of each object:

1. **Desired state** computed by your Pulumi program.
2. **Prior state** recorded in the Pulumi state backend.
3. **Live state** fetched from the Kubernetes API server.

Because the provider tracks live API server responses in Pulumi state, downstream cloud or Kubernetes resources can reference dynamically assigned fields—such as a `LoadBalancer` hostname or an auto-generated `Service` cluster IP—through standard `Output[T]` dependencies.

## Server-Side Apply and Field Ownership

Traditional client-side apply (`kubectl apply`) serializes the entire last-applied manifest into the `kubectl.kubernetes.io/last-applied-configuration` annotation. When another controller—such as a HorizontalPodAutoscaler modifying `spec.replicas`, a mutating admission webhook injecting sidecars, or an operator updating status and annotations—touches the same object, client-side three-way merges frequently overwrite controller-managed fields or fail with patch conflicts.

Kubernetes **Server-Side Apply (SSA)** moves diffing and field ownership to the API server. Instead of sending a JSON merge patch computed on the client, `pulumi-kubernetes` sends the desired resource intent with `Content-Type: application/apply-patch+yaml` and a dedicated `fieldManager` identifier (`pulumi-kubernetes-<hash>`). Kubernetes records per-field ownership in `metadata.managedFields`.

### Enabling Server-Side Apply

In `pulumi-kubernetes` v4+, Server-Side Apply is enabled by default. Setting it explicitly on the provider makes the behavior clear across upgrades and mixed environments:

```python
import pulumi_kubernetes as k8s

k8s_provider = k8s.Provider(
    "cluster-k8s",
    kubeconfig=cluster.kubeconfig,
    enable_server_side_apply=True,
)
```

### Resolving Field Conflicts with `patchForce`

If another field manager (for example, `kubectl-client-side-apply` from an earlier manual deployment or an external controller) already owns a field that Pulumi now declares, the API server rejects the apply with a `409 Conflict`.

You have two ways to resolve ownership conflicts:

- **Targeted override (recommended):** Add the `pulumi.com/patchForce: "true"` annotation to the specific resource taking over ownership.
- **Provider-wide override:** Set `enable_patch_force=True` on `k8s.Provider` during one-time migrations from client-side apply.

```python
import pulumi
import pulumi_kubernetes as k8s

app_deployment = k8s.apps.v1.Deployment(
    "api-deployment",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="api",
        namespace="production",
        annotations={
            "pulumi.com/patchForce": "true",
        },
    ),
    spec=k8s.apps.v1.DeploymentSpecArgs(
        # Omit replicas if an HPA manages spec.replicas;
        # SSA leaves unowned fields untouched.
        selector=k8s.meta.v1.LabelSelectorArgs(
            match_labels={"app": "api"},
        ),
        template=k8s.core.v1.PodTemplateSpecArgs(
            metadata=k8s.meta.v1.ObjectMetaArgs(
                labels={"app": "api"},
            ),
            spec=k8s.core.v1.PodSpecArgs(
                containers=[
                    k8s.core.v1.ContainerArgs(
                        name="api",
                        image="ghcr.io/example/api:1.4.2",
                    )
                ],
            ),
        ),
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)
```

> [!TIP]
> Under Server-Side Apply, omit fields managed by other controllers (such as `spec.replicas` when an HPA is attached). Because Pulumi only claims ownership of fields present in its apply payload, omitted fields remain under the HPA's ownership without drift.

## The Readiness Await Engine

`kubectl apply` exits as soon as the API server persists the manifest in etcd—even if the container image fails with `ImagePullBackOff` or pods crash-loop. By contrast, `pulumi-kubernetes` includes an **await engine** that watches Kubernetes events, `Pod` conditions, `EndpointSlice` readiness, and controller rollout conditions (`Available`, `Progressing`, `Ready`) before marking a resource complete.

This matters for two reasons:

1. **Fail-fast deployments:** A broken image tag or failing readiness probe fails `pulumi up` immediately instead of silently succeeding in CI.
2. **Ordered provisioning:** A database migration `Job` or smoke test depending on a `Deployment` does not start until the `Deployment` reaches full availability.

### Controlling Await Behavior with Annotations

Certain resources legitimately cannot become ready during a single `pulumi up`—for example, a `Service` created before its backing workload exists, a `Job` intended to run asynchronously, or a custom resource whose operator reconciles out-of-band.

| Annotation | Effect | Common Use Case |
| :--- | :--- | :--- |
| `pulumi.com/skipAwait: "true"` | Marks resource ready as soon as the API server accepts it | Async `Job`, pre-provisioned `Service`, CRD/webhook bootstrap |
| `pulumi.com/timeoutSeconds: "900"` | Overrides the default await timeout (600s for most workloads) | Large ML/JVM images or slow StatefulSet storage attachments |
| `pulumi.com/replaceUnready: "true"` | Forces replacement if an immutable resource (e.g., `Job`) fails | Idempotent one-off migration Jobs |

```python
migration_job = k8s.batch.v1.Job(
    "async-backfill",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="async-backfill",
        annotations={
            "pulumi.com/skipAwait": "true",
        },
    ),
    spec=k8s.batch.v1.JobSpecArgs(
        template=k8s.core.v1.PodTemplateSpecArgs(
            spec=k8s.core.v1.PodSpecArgs(
                restart_policy="Never",
                containers=[
                    k8s.core.v1.ContainerArgs(
                        name="backfill",
                        image="ghcr.io/example/backfill:1.0.0",
                    )
                ],
            ),
        ),
    ),
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)
```

## Choosing Between `helm.v3.Release` and `helm.v4.Chart`

Pulumi offers two distinct Helm integration models. Choosing the right one depends on whether you want **server-side Helm lifecycle compatibility** or **full per-resource Pulumi visibility**.

| Dimension | `helm.v3.Release` | `helm.v4.Chart` |
| :--- | :--- | :--- |
| **Execution model** | Runs Helm SDK; stores `sh.helm.release.v1.*` Secrets in cluster | Renders templates client-side into Pulumi resources |
| **`pulumi preview` diff** | Shows diff on `values` / `version` inputs only | Shows exact diff on every `Deployment`, `Service`, `ConfigMap`, and RBAC rule |
| **Helm CLI compatibility** | Full (`helm list`, `helm status`, `helm history` work) | None (no Helm release Secret is written) |
| **Helm hooks** | Executes `pre-install`, `post-upgrade`, `test` hooks natively | Converts hooks or skips them depending on chart structure |
| **SSA & transforms** | Managed by Helm's internal applier | Full Pulumi SSA field ownership, `ResourceOptions`, and transforms |
| **CrossGuard policy checks** | Only inspects `Release` inputs | Inspects every rendered Kubernetes manifest before apply |

### Using `helm.v3.Release`

Use `helm.v3.Release` when platform teams rely on `helm` CLI inspection or when third-party charts depend heavily on complex Helm lifecycle hooks (such as database upgrade hooks or cert-manager hook jobs):

```python
ingress_nginx = k8s.helm.v3.Release(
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

### Using `helm.v4.Chart`

Use `helm.v4.Chart` when you want every rendered Kubernetes object tracked in Pulumi state, audited by CrossGuard policies, and diffed resource-by-resource during `pulumi preview`:

```python
metrics_server = k8s.helm.v4.Chart(
    "metrics-server",
    chart="metrics-server",
    version="3.12.2",
    namespace="kube-system",
    repository_opts=k8s.helm.v4.RepositoryOptsArgs(
        repo="https://kubernetes-sigs.github.io/metrics-server/",
    ),
    values={
        "args": ["--kubelet-preferred-address-types=InternalIP"],
    },
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)
```

> [!NOTE]
> `helm.v4.Chart` replaces the older `helm.v3.Chart` API, adding first-class Server-Side Apply support, `Output`-aware `values`, and cleaner dependency propagation across rendered child resources.

## Adopting Existing Manifests with `ConfigGroup` and Transforms

When migrating existing YAML directories, vendor install manifests (such as CRDs), or Kustomize output, `k8s.yaml.v2.ConfigGroup` and `k8s.yaml.ConfigGroup` let Pulumi manage raw YAML without rewriting every object into Python classes.

With `k8s.yaml.ConfigGroup`, you can attach Python `transformations` to inject standard labels, enforce namespaces, or add `skipAwait` annotations dynamically across every manifest in the bundle:

```python
def stamp_platform_metadata(obj: dict, opts: pulumi.ResourceOptions) -> None:
    metadata = obj.setdefault("metadata", {})
    labels = metadata.setdefault("labels", {})
    labels["managed-by"] = "pulumi"
    labels["platform-tier"] = "core"

    # Prevent CRDs or webhooks from blocking downstream rollouts
    if obj.get("kind") == "CustomResourceDefinition":
        annotations = metadata.setdefault("annotations", {})
        annotations["pulumi.com/skipAwait"] = "true"


vendor_manifests = k8s.yaml.ConfigGroup(
    "vendor-crds",
    files=["manifests/*.yaml"],
    transformations=[stamp_platform_metadata],
    opts=pulumi.ResourceOptions(provider=k8s_provider),
)
```

For `k8s.yaml.v2.ConfigGroup`, which uses Server-Side Apply natively and supports `Output`-typed YAML inputs, use Pulumi's standard `transforms` on `ResourceOptions` to mutate resource properties uniformly across all child resources.

## Explicit `k8s.Provider` After Cluster Creation

Never rely on the ambient default Kubernetes provider (`~/.kube/config` or `KUBECONFIG`) in stacks that provision a cluster or target multiple clusters. If the default provider is used, Pulumi attempts to read your local workstation's kubeconfig—which either fails when no cluster exists yet or silently deploys into the wrong context.

Always instantiate an explicit `k8s.Provider` wired to the cluster's `kubeconfig` output and pass it via `ResourceOptions(provider=...)`:

```python
cluster = eks.Cluster("prod-eks", vpc_id=vpc.id, subnet_ids=private_subnet_ids)

eks_provider = k8s.Provider(
    "prod-eks-k8s",
    kubeconfig=cluster.kubeconfig,
    enable_server_side_apply=True,
)

app_ns = k8s.core.v1.Namespace(
    "app-ns",
    metadata=k8s.meta.v1.ObjectMetaArgs(name="payments"),
    opts=pulumi.ResourceOptions(provider=eks_provider),
)
```

> [!WARNING]
> Passing `kubeconfig` as an `Output[str]` automatically establishes an implicit dependency on the cluster resource. You do not need a redundant `depends_on=[cluster]` on every Kubernetes object; passing `provider=eks_provider` orders everything cleanly.

## GitOps Handoff with `render_yaml_to_directory`

Organizations running Argo CD or Flux often want Pulumi to synthesize typed, validated Kubernetes manifests (including outputs from cloud resources like RDS endpoints or IAM Role ARNs) while letting the GitOps controller perform the actual cluster reconciliation.

Setting `render_yaml_to_directory` on `k8s.Provider` switches the provider into offline manifest-rendering mode:

```python
gitops_provider = k8s.Provider(
    "gitops-render",
    render_yaml_to_directory="./rendered-manifests",
    enable_server_side_apply=True,
)
```

During `pulumi up`, Pulumi writes ordered YAML files (`0-crd/`, `1-manifest/`) to `./rendered-manifests` instead of contacting a Kubernetes API server. CI pipelines can then commit the rendered directory to a GitOps repository without holding cluster credentials.

## Lab: Dry-Run Kubernetes Manifest Synthesis

This self-contained lab uses `render_yaml_to_directory` so you can run `pulumi preview` and `pulumi up` locally with no Kubernetes cluster, inspect the generated YAML, and verify `ConfigGroup` transformations and await annotations.

Create a project directory with `Pulumi.yaml` and `__main__.py`:

```yaml
# Pulumi.yaml
name: k8s-render-lab
runtime:
  name: python
  options:
    virtualenv: venv
description: Offline Kubernetes manifest synthesis with SSA and ConfigGroup transforms
```

```python
# __main__.py
import pulumi
import pulumi_kubernetes as k8s

# 1. Explicit provider in YAML-render mode (no live cluster needed)
render_provider = k8s.Provider(
    "yaml-renderer",
    render_yaml_to_directory="./rendered",
    enable_server_side_apply=True,
)

# 2. Typed Namespace
ns = k8s.core.v1.Namespace(
    "checkout-ns",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="checkout",
        labels={"environment": "staging"},
    ),
    opts=pulumi.ResourceOptions(provider=render_provider),
)

# 3. Typed Deployment with patchForce for SSA field takeover
deployment = k8s.apps.v1.Deployment(
    "checkout-api",
    metadata=k8s.meta.v1.ObjectMetaArgs(
        name="checkout-api",
        namespace=ns.metadata.name,
        annotations={"pulumi.com/patchForce": "true"},
    ),
    spec=k8s.apps.v1.DeploymentSpecArgs(
        selector=k8s.meta.v1.LabelSelectorArgs(
            match_labels={"app": "checkout-api"},
        ),
        template=k8s.core.v1.PodTemplateSpecArgs(
            metadata=k8s.meta.v1.ObjectMetaArgs(
                labels={"app": "checkout-api"},
            ),
            spec=k8s.core.v1.PodSpecArgs(
                containers=[
                    k8s.core.v1.ContainerArgs(
                        name="api",
                        image="ghcr.io/example/checkout-api:2.1.0",
                        ports=[k8s.core.v1.ContainerPortArgs(container_port=8080)],
                    )
                ],
            ),
        ),
    ),
    opts=pulumi.ResourceOptions(provider=render_provider),
)

# 4. Raw YAML ConfigGroup with Python transformation
def inject_standard_labels(obj: dict, opts: pulumi.ResourceOptions) -> None:
    meta = obj.setdefault("metadata", {})
    meta["namespace"] = "checkout"
    labels = meta.setdefault("labels", {})
    labels["managed-by"] = "pulumi"
    if obj.get("kind") == "Service":
        annotations = meta.setdefault("annotations", {})
        annotations["pulumi.com/skipAwait"] = "true"


raw_service_yaml = """
apiVersion: v1
kind: Service
metadata:
  name: checkout-api
spec:
  selector:
    app: checkout-api
  ports:
    - port: 80
      targetPort: 8080
"""

service_group = k8s.yaml.ConfigGroup(
    "checkout-svc-group",
    yaml=[raw_service_yaml],
    transformations=[inject_standard_labels],
    opts=pulumi.ResourceOptions(provider=render_provider, depends_on=[ns]),
)

pulumi.export("rendered_directory", "./rendered")
pulumi.export("namespace_name", ns.metadata.name)
```

Initialize the stack and run the synthesis:

```bash
python3 -m venv venv
venv/bin/pip install pulumi pulumi-kubernetes
pulumi login --local
pulumi stack init dev
pulumi up --yes
find rendered -type f | sort
```

Inspecting the files under `rendered/1-manifest/` confirms that the `Deployment` carries `pulumi.com/patchForce: "true"`, the `Service` carries `namespace: checkout`, `managed-by: pulumi`, and `pulumi.com/skipAwait: "true"`, and all resources are ready for GitOps handoff or cluster application.
