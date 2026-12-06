---
title: Your First Application
---
# Your First Application

An Argo CD `Application` is a Kubernetes custom resource (`argoproj.io/v1alpha1`) that binds a **source** (a Git repository, revision, and path) to a **destination** (a target cluster and namespace), along with a **sync policy** governing how changes are applied. Creating your first `Application` with manual sync lets you observe the entire Git-to-cluster pipeline step by step before enabling automation.

## Anatomy of an `Application` Manifest

Save the following manifest as `guestbook-app.yaml`. It points to the official Argo CD example repository's `guestbook` directory and targets the local `demo-dev` namespace on `in-cluster`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: guestbook
  namespace: argocd
  finalizers:
    - resources-finalizer.argocd.argoproj.io
spec:
  project: default
  source:
    repoURL: https://github.com/argoproj/argocd-example-apps.git
    targetRevision: HEAD
    path: guestbook
  destination:
    server: https://kubernetes.default.svc
    namespace: demo-dev
  syncPolicy:
    syncOptions:
      - CreateNamespace=true
```

Key fields to understand:
- **`metadata.namespace: argocd`**: All `Application` CRDs live in the Argo CD control plane namespace, *not* in the target `demo-dev` namespace.
- **`metadata.finalizers`**: Adding `resources-finalizer.argocd.argoproj.io` ensures that deleting the `Application` object cascades and deletes the managed resources in `demo-dev`. Without it, deleting the `Application` leaves orphan workloads behind.
- **`spec.project: default`**: References the built-in `default` `AppProject`, which permits all repositories, clusters, and namespaces. Production setups replace this with team-scoped projects.
- **`spec.destination.server`**: Uses the internal cluster API address `https://kubernetes.default.svc`. You may alternatively specify `name: in-cluster`, but never both `server` and `name` at the same time.
- **`CreateNamespace=true`**: Instructs Argo CD to create `demo-dev` automatically if it does not already exist.

## Creating the Application Declaratively vs. Imperatively

Apply the manifest with `kubectl` (preferred for GitOps because the `Application` definition itself is version-controlled):

```bash
kubectl apply -f guestbook-app.yaml
```

Alternatively, the `argocd` CLI can generate and register the exact same object imperatively:

```bash
argocd app create guestbook \
  --repo https://github.com/argoproj/argocd-example-apps.git \
  --path guestbook \
  --dest-server https://kubernetes.default.svc \
  --dest-namespace demo-dev \
  --sync-option CreateNamespace=true
```

> [!TIP]
> You can export any imperatively created `Application` into clean YAML with `argocd app get guestbook -o yaml` and commit it to your GitOps repository.

## Inspecting Initial State Before Syncing

Because `syncPolicy.automated` is omitted, Argo CD fetches the manifests, compares them against the empty `demo-dev` namespace, and stops in an `OutOfSync` + `Missing` state:

```bash
argocd app get guestbook
```

```text
Name:               argocd/guestbook
Project:            default
Server:             https://kubernetes.default.svc
Namespace:          demo-dev
URL:                https://localhost:8080/applications/guestbook
Source:
- Repo:             https://github.com/argoproj/argocd-example-apps.git
  Target:           HEAD
  Path:             guestbook
SyncWindow:         Sync Allowed
Sync Status:        OutOfSync from HEAD (53e28ff)
Health Status:      Missing

GROUP  KIND        NAMESPACE  NAME          STATUS     HEALTH   HOOK  MESSAGE
       Service     demo-dev   guestbook-ui  OutOfSync  Missing
apps   Deployment  demo-dev   guestbook-ui  OutOfSync  Missing
```

Preview the exact objects that will be created:

```bash
argocd app diff guestbook
```

## Triggering and Waiting for the First Sync

Run the manual sync and block until all resources are both `Synced` and `Healthy`:

```bash
argocd app sync guestbook
argocd app wait guestbook --sync --health --timeout 120
```

Verify the live workload directly with `kubectl` in the target namespace:

```bash
kubectl get all -n demo-dev
```

```text
NAME                                READY   STATUS    RESTARTS   AGE
pod/guestbook-ui-7d9c8b6f4-x9k2m    1/1     Running   0          25s

NAME                   TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)   AGE
service/guestbook-ui   ClusterIP   10.43.112.48    <none>        80/TCP    25s

NAME                           READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/guestbook-ui   1/1     1            1           25s
```

Inspect the Argo CD tracking annotation added to the live `Deployment` so you can see how the controller ties cluster objects back to `guestbook`:

```bash
kubectl get deployment guestbook-ui -n demo-dev -o jsonpath='{.metadata.annotations.argocd\.argoproj\.io/tracking-id}'; echo
```

## Failure Modes

- **`InvalidSpecError: destination server and name cannot both be set`**: Providing both `spec.destination.server` and `spec.destination.name` fails validation. Specify only one.
- **`ComparisonError: rpc error: code = NotFound`**: Usually caused by a typo in `spec.source.path` or `targetRevision`, or a private Git repository that has not been registered with `argocd repo add`.
- **`namespaces "demo-dev" not found`**: Occurs when `demo-dev` does not exist and `CreateNamespace=true` was omitted from `spec.syncPolicy.syncOptions`.
- **Stuck `Terminating` on `Application` delete**: If the target cluster is unreachable while `resources-finalizer.argocd.argoproj.io` is present, Argo CD cannot delete the remote resources and the `Application` hangs in `Terminating`. Only strip the finalizer after confirming the remote resources are cleaned up or no longer needed.
