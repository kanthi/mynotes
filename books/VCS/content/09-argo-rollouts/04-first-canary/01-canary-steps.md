---
title: Canary Strategy and Steps
---

# Canary Strategy and Steps

A Kubernetes `Deployment` with `RollingUpdate` couples pod replacement to capacity: as new pods become `Ready`, the `Service` immediately sends them an equal share of traffic, and old pods are terminated as `maxSurge` and `maxUnavailable` permit. There is no built-in way to hold a release at 10% traffic, wait for human sign-off, or gate progression on error-rate metrics.

An Argo Rollouts `Rollout` replaces `Deployment` and introduces `spec.strategy.canary`—a declarative state machine executed by the Rollouts controller. Each step in `steps` either changes traffic/replica proportions, pauses execution, or triggers automated verification before advancing.

## The Canary State Machine

The controller tracks the current position in `status.currentStepIndex` and reconciles the `stable` and `canary` `ReplicaSet` objects to match that step's target state. When a new `spec.template` hash is observed:

1. The controller creates a new `ReplicaSet` for the canary revision (unless `dynamicStableScale` or an aborted state changes the target).
2. `status.currentStepIndex` resets to `0`.
3. The controller executes step `0`. If the step completes immediately (for example, `setWeight` without a blocking condition once pods are ready), `currentStepIndex` increments.
4. When the controller reaches a `pause` step, it halts progression until either the configured `duration` elapses or an operator issues a promotion command.
5. Once the final step completes, the canary `ReplicaSet` becomes the new `stable` revision, `stable` scales down after `scaleDownDelaySeconds` (default `30`), and `status.phase` transitions to `Healthy`.

> [!NOTE]
> Modifying `spec.template` while a canary is already in progress aborts the in-flight steps for the old canary revision and restarts the state machine from `currentStepIndex: 0` with the new pod template.

## Core Step Primitives

| Step | Purpose | Blocking Behavior |
| :--- | :--- | :--- |
| `setWeight` | Sets the target percentage (`0`–`100`) of traffic or replicas allocated to the canary revision. | Blocks until the required canary pods are `Ready` (and traffic router weights update, if configured). |
| `pause` | Halts progression for a fixed time (`duration: 5m`) or indefinitely (`pause: {}`). | Blocks until duration expires or `kubectl argo rollouts promote` is run. |
| `setCanaryScale` | Decouples canary replica count from `setWeight` (primarily used with traffic routers or shadow testing). | Blocks until the requested replica count or weight-derived replica count is `Ready`. |
| `analysis` | Instantiates an `AnalysisRun` from an `AnalysisTemplate` inline at this step. | Blocks until the `AnalysisRun` reaches `Successful`, `Failed`, or `Error`. |
| `experiment` | Spawns ephemeral `ReplicaSet`s for side-by-side comparison during a step. | Blocks until the `Experiment` completes. |

### Replica-Based Weighting Math

When `trafficRouting` is omitted, Argo Rollouts approximates `setWeight` by scaling the canary and stable `ReplicaSet`s. Because Kubernetes `Service` endpoints distribute connections evenly across all `Ready` pods, a `setWeight: 20` step on a `Rollout` with `replicas: 5` scales the canary `ReplicaSet` to `1` pod and the stable `ReplicaSet` to `4` pods (`1 / 5 = 20%`).

For replica counts that do not divide cleanly, the controller rounds `replicas * weight / 100` to the nearest integer (with `maxSurge` and `maxUnavailable` constraining how many total pods may exist simultaneously during transitions).

> [!WARNING]
> Replica-based weighting has coarse granularity at low replica counts. With `replicas: 2` and `setWeight: 10`, `round(2 * 0.10) = 0`, meaning `0` canary pods are scheduled unless `maxSurge` forces at least one, or `1` pod is scheduled (`50%` actual traffic). Use a traffic router such as Istio or Gateway API when you need exact single-digit percentages.

## Runnable Canary Rollout Example

The following manifests define a standard `Service` and a `Rollout` with a three-stage replica-based canary: 20% for 60 seconds, 50% with an indefinite manual gate, and then 100%.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: payments-api
  namespace: default
spec:
  selector:
    app: payments-api
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: payments-api
  namespace: default
spec:
  replicas: 5
  revisionHistoryLimit: 3
  progressDeadlineSeconds: 600
  progressDeadlineAbort: true
  selector:
    matchLabels:
      app: payments-api
  template:
    metadata:
      labels:
        app: payments-api
    spec:
      containers:
        - name: app
          image: argoproj/rollouts-demo:blue
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /color
              port: 8080
            initialDelaySeconds: 2
            periodSeconds: 5
  strategy:
    canary:
      maxSurge: "25%"
      maxUnavailable: 0
      scaleDownDelaySeconds: 30
      steps:
        - setWeight: 20
        - pause:
            duration: 60s
        - setWeight: 50
        - pause: {}
```

Apply the manifests and verify the initial `Healthy` revision:

```bash
kubectl apply -f payments-api.yaml
kubectl argo rollouts get rollout payments-api --watch
```

Trigger a canary release by updating the container image:

```bash
kubectl argo rollouts set image payments-api app=argoproj/rollouts-demo:green
```

With `replicas: 5` and `maxUnavailable: 0`:
- At `setWeight: 20`, the controller scales the green `ReplicaSet` to `1` pod while keeping `5` blue pods running (`6` total, within `maxSurge: "25%"` rounded up to `2`).
- After `60s`, execution advances to `setWeight: 50`: green scales to `3` pods and blue scales down to `3` (or `2` once green pods pass `readinessProbe`), pausing indefinitely at `pause: {}`.

## Production Guardrails and Failure Modes

### `progressDeadlineSeconds` vs Long Pauses

`progressDeadlineSeconds` (default `600`) measures the time since the `Rollout` last made forward progress toward becoming `Healthy`. A timed `pause` (`duration: 30m`) or an indefinite `pause: {}` does **not** trip `progressDeadlineSeconds` while paused—the controller pauses the progress deadline timer during `Paused` state.

However, if a `setWeight` step cannot bring the required canary pods to `Ready` within `progressDeadlineSeconds` (for example, `ImagePullBackOff` or failing `readinessProbe`), the `Rollout` transitions to `Degraded`. Setting `progressDeadlineAbort: true` instructs the controller to automatically abort the canary and restore `100%` traffic to `stable` when that deadline expires, rather than leaving broken canary pods serving partial traffic.

### `maxUnavailable: 0` with `replicas: 1`

If you set `replicas: 1`, `maxUnavailable: 0`, and `maxSurge: 0`, the controller cannot create a canary pod without exceeding `maxSurge: 0` and cannot terminate the stable pod without violating `maxUnavailable: 0`. Always configure `maxSurge: 1` (or `"25%"` or higher) when `maxUnavailable: 0`.

### Omitting `pause` Steps

A `steps` list containing only `setWeight: 20` followed by `setWeight: 50` without `pause` or `analysis` steps between them offers minimal protection: as soon as the 20% pods pass `readinessProbe`, the controller immediately advances to 50%, then 100%. Every `setWeight` intended for observation must be followed by `pause` or a blocking `analysis` step.

### Scale-Down Delay During Rapid Rollbacks

`scaleDownDelaySeconds` (default `30`) keeps the old `ReplicaSet` pods alive briefly after traffic shifts away from them. In environments with slow endpoint propagation (for example, cloud load balancers or large kube-proxy `iptables` rule sets), increasing `scaleDownDelaySeconds: 60` prevents in-flight requests from hitting terminating pods.
