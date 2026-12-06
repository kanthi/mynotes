---
title: Manifests and Verify
---
# Manifests and Verify

With the `rollouts-lab` cluster and Argo Rollouts controller running, deploy a baseline `Rollout` and its `Service`s, then verify that the controller establishes a healthy `stable` `ReplicaSet` before introducing any canary changes.

## Baseline Lab Manifests

Create a dedicated `rollouts-lab` namespace and save the baseline manifests to `lab-base.yaml`. This workload uses `argoproj/rollouts-demo:blue`, which renders colored tiles in a web UI and returns HTTP `200` on `/`.

```yaml
# lab-base.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: rollouts-lab
---
apiVersion: v1
kind: Service
metadata:
  name: rollouts-demo-stable
  namespace: rollouts-lab
spec:
  ports:
    - name: http
      port: 80
      targetPort: http
      protocol: TCP
  selector:
    app: rollouts-demo
---
apiVersion: v1
kind: Service
metadata:
  name: rollouts-demo-canary
  namespace: rollouts-lab
spec:
  ports:
    - name: http
      port: 80
      targetPort: http
      protocol: TCP
  selector:
    app: rollouts-demo
---
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: rollouts-demo
  namespace: rollouts-lab
spec:
  replicas: 4
  revisionHistoryLimit: 3
  selector:
    matchLabels:
      app: rollouts-demo
  strategy:
    canary:
      canaryService: rollouts-demo-canary
      stableService: rollouts-demo-stable
      steps:
        - setWeight: 25
        - pause: {}
        - setWeight: 50
        - pause: { duration: 30s }
        - setWeight: 75
        - pause: { duration: 30s }
  template:
    metadata:
      labels:
        app: rollouts-demo
    spec:
      containers:
        - name: rollouts-demo
          image: argoproj/rollouts-demo:blue
          ports:
            - name: http
              containerPort: 8080
              protocol: TCP
          resources:
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              memory: 128Mi
          readinessProbe:
            httpGet:
              path: /
              port: http
            initialDelaySeconds: 2
            periodSeconds: 5
```

> [!NOTE]
> Even without a `TrafficRouter` configured yet, declaring `stableService` and `canaryService` lets you observe how the controller injects `rollouts-pod-template-hash` into each `Service`'s selector.

## Apply and Verify Steady State

Apply the manifest and watch the `Rollout` converge to `Healthy`:

```bash
kubectl apply -f lab-base.yaml
kubectl argo rollouts get rollout rollouts-demo -n rollouts-lab --watch
```

Once all 4 pods pass readiness, `kubectl argo rollouts get rollout` reports:

```text
Name:            rollouts-demo
Namespace:       rollouts-lab
Status:          ✔ Healthy
Strategy:        Canary
  Step:          6/6
  SetWeight:     100
  ActualWeight:  100
Images:          argoproj/rollouts-demo:blue (stable)
Replicas:
  Desired:       4
  Current:       4
  Updated:       4
  Ready:         4
  Available:     4

NAME                                       KIND        STATUS     AGE    INFO
⟳ rollouts-demo                            Rollout     ✔ Healthy  42s
└──# revision:1
   └──⧉ rollouts-demo-687d76d798           ReplicaSet  ✔ Healthy  42s    stable
      ├──□ rollouts-demo-687d76d798-4k9p2  Pod         ✔ Running  42s    ready:1/1
      ├──□ rollouts-demo-687d76d798-9x2m7  Pod         ✔ Running  42s    ready:1/1
      ├──□ rollouts-demo-687d76d798-f8t1v  Pod         ✔ Running  42s    ready:1/1
      └──□ rollouts-demo-687d76d798-q3n5z  Pod         ✔ Running  42s    ready:1/1
```

Notice `Step: 6/6`: on initial creation (when no `stableRS` exists yet), a `Rollout` skips all canary steps and promotes revision `1` directly to `stable`.

## Smoke-Test Service Endpoints and Hash Injection

Verify that both `Service`s have `EndpointSlice` entries and that the controller pinned `rollouts-pod-template-hash` on the `Service` selectors:

```bash
kubectl get svc rollouts-demo-stable rollouts-demo-canary -n rollouts-lab -o wide
kubectl get endpointslices -n rollouts-lab -l kubernetes.io/service-name=rollouts-demo-stable
```

Forward port `8080` to test HTTP responses from `rollouts-demo-stable`:

```bash
kubectl port-forward -n rollouts-lab svc/rollouts-demo-stable 8080:80 &
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/
```

A `200` response confirms the service, `EndpointSlice`, and container port wiring are valid.

## Verification Checklist and Common Bootstrap Errors

| Symptom | Likely Cause | Fix |
| --- | --- | --- |
| `InvalidSpec` on `Rollout` | `canaryService` or `stableService` name typo | Match `metadata.name` of both `Service`s exactly |
| `Endpoints` empty on `rollouts-demo-stable` | `Service.spec.selector` missing `app: rollouts-demo` | Align `Service.spec.selector` with `Rollout.spec.selector.matchLabels` |
| Pods stuck in `Pending` | Node memory/CPU exhausted | Lower `resources.requests` or prune unused pods in `kind` |

With the lab verified in a `Healthy` steady state, move to [Theory: A Step is a Promise About Traffic or Replicas, Then a Pause](../04-first-canary/00-theory.md).
