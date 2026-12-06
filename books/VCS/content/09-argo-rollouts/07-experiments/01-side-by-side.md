---
title: Running Versions Side by Side
---

# Running Versions Side by Side

An `Experiment` can run either as a **standalone** custom resource or **embedded** inside a `Rollout` canary step. Both forms launch multiple `ReplicaSet`s concurrently with isolated pod-template hashes, allowing you to compare versions under identical cluster and traffic conditions.

## Standalone Experiment Manifest

A standalone `Experiment` defines `spec.templates[]` (full `PodTemplateSpec` definitions), a `duration`, and optional `scaleDownDelaySeconds`. Each template receives its own `ReplicaSet` and unique `rollouts-pod-template-hash` label.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Experiment
metadata:
  name: recommendation-ab-test
  namespace: ml-serving
spec:
  duration: 15m
  progressDeadlineSeconds: 300
  scaleDownDelaySeconds: 30
  templates:
    - name: baseline
      replicas: 2
      selector:
        matchLabels:
          app: recommender
          experiment-variant: baseline
      template:
        metadata:
          labels:
            app: recommender
            experiment-variant: baseline
        spec:
          containers:
            - name: recommender
              image: ghcr.io/acme/recommender:v2.4.0
              ports:
                - containerPort: 8080
              resources:
                requests:
                  cpu: 250m
                  memory: 512Mi
    - name: candidate-quantized
      replicas: 2
      selector:
        matchLabels:
          app: recommender
          experiment-variant: candidate-quantized
      template:
        metadata:
          labels:
            app: recommender
            experiment-variant: candidate-quantized
        spec:
          containers:
            - name: recommender
              image: ghcr.io/acme/recommender:v2.5.0-int8
              ports:
                - containerPort: 8080
              resources:
                requests:
                  cpu: 250m
                  memory: 512Mi
```

Apply and watch the `Experiment` with `kubectl argo rollouts`:

```bash
kubectl apply -f recommendation-ab-test.yaml
kubectl argo rollouts get experiment recommendation-ab-test -n ml-serving --watch
```

## Routing Traffic Without Polluting Production

Creating ReplicaSets alone does not send traffic to them. To expose side-by-side versions safely:

1. **Ensure the production `Service` selector excludes experiment pods.** If production uses `selector: { app: recommender }`, both `baseline` and `candidate-quantized` pods will immediately receive production traffic! Either add a differentiating label to production (e.g., `role: production` on the Rollout, omitted on the Experiment) or use a dedicated label like `app: recommender-exp`.
2. **Create per-variant `Service`s (or use `Experiment` template services) for routing.** With separate Services targeting `experiment-variant: baseline` and `experiment-variant: candidate-quantized`, an Istio `VirtualService`, Gateway API `HTTPRoute`, or NGINX Ingress can mirror or header-route traffic to each variant:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: recommender-baseline
  namespace: ml-serving
spec:
  selector:
    app: recommender
    experiment-variant: baseline
  ports:
    - name: http
      port: 80
      targetPort: 8080
---
apiVersion: v1
kind: Service
metadata:
  name: recommender-candidate
  namespace: ml-serving
spec:
  selector:
    app: recommender
    experiment-variant: candidate-quantized
  ports:
    - name: http
      port: 80
      targetPort: 8080
```

> [!WARNING]
> Always verify `kubectl get endpoints <prod-service> -n <namespace>` after starting an `Experiment`. If the experiment pod IPs appear in the production Service's endpoints, your label selectors overlap.

## Embedding an Experiment in a Rollout Step

When you want a side-by-side comparison to gate a `Rollout`, use `steps[].experiment`. Instead of duplicating full pod specs, each template uses `specRef: stable` or `specRef: canary` to copy the PodTemplateSpec directly from the Rollout's `stable` or `canary` ReplicaSet:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: recommender
  namespace: ml-serving
spec:
  replicas: 6
  selector:
    matchLabels:
      app: recommender
      role: production
  template:
    metadata:
      labels:
        app: recommender
        role: production
    spec:
      containers:
        - name: recommender
          image: ghcr.io/acme/recommender:v2.5.0-int8
          ports:
            - containerPort: 8080
  strategy:
    canary:
      steps:
        - experiment:
            duration: 10m
            templates:
              - name: baseline
                specRef: stable
                replicas: 1
                metadata:
                  labels:
                    role: experiment-baseline
                selector:
                  matchLabels:
                    app: recommender
                    role: experiment-baseline
              - name: canary
                specRef: canary
                replicas: 1
                metadata:
                  labels:
                    role: experiment-canary
                selector:
                  matchLabels:
                    app: recommender
                    role: experiment-canary
            analyses:
              - name: baseline-vs-canary
                templateName: compare-variants
        - setWeight: 20
        - pause: { duration: 5m }
        - setWeight: 100
```

Notice how `metadata.labels` and `selector.matchLabels` override `role: production` with `role: experiment-baseline` and `role: experiment-canary`. This guarantees the temporary experiment pods stay isolated from the production `Service` (`role: production`) while running the exact container images, environment variables, and resource limits of `stable` and `canary`.

## Early Termination and Manual Control

You can stop a running standalone `Experiment` early without deleting it (preserving its `ReplicaSet`s and `AnalysisRun`s for inspection) by setting `spec.terminate: true`:

```bash
kubectl patch experiment recommendation-ab-test -n ml-serving \
  --type merge -p '{"spec":{"terminate":true}}'
```

## Common Failure Modes

- **ResourceQuota exhaustion**: Embedded experiments spin up additional pods on top of `Rollout.spec.replicas`. A Rollout with `replicas: 10` running a 2+2 experiment requires `14` pods' worth of CPU/memory headroom. Account for this surge in namespace `ResourceQuota` and `ClusterAutoscaler` / Karpenter budgets.
- **Missing `selector` override on `specRef` templates**: Omitting `selector` when using `specRef: stable` inherits the Rollout's selector, causing the experiment `ReplicaSet` to adopt or collide with production pods. Always specify distinct `metadata.labels` and `selector.matchLabels` per experiment template.

Next, see [Analysis During Experiments](02-analysis-during-experiments.md) to wire `AnalysisTemplate`s into side-by-side runs.
