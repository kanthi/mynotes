---
title: 'Project: GPU Inference Autoscaling & Argo Rollouts Progressive Delivery'
---

# Project: GPU Inference Autoscaling & Argo Rollouts Progressive Delivery

Serving Large Language Models (LLMs) in production breaks conventional Kubernetes deployment assumptions. GPU pods have 15–60 second cold-start times while loading multi-gigabyte weights into VRAM, CPU/GPU utilization metrics saturate before latency degrades, and an unvalidated model or quantization change can silently inflate Time To First Token (TTFT) or corrupt outputs. This project combines **KEDA** queue-depth autoscaling, **Karpenter** GPU node provisioning, and **Argo Rollouts** with Gateway API traffic splitting and Prometheus SLI analysis.

## Inference Architecture and GPU Node Provisioning

A production inference stack separates cluster autoscaling, workload autoscaling, and traffic shifting:

1. **Karpenter GPU `NodePool`**: Provisions dedicated GPU nodes (such as AWS `g6.xlarge` or `p5` instances) with `nvidia.com/gpu` limits and `consolidationPolicy: WhenEmpty` so active inference nodes are never disrupted mid-generation.
2. **Model Weight Delivery**: Weights are pre-cached on local NVMe or mounted via a read-only OCI modelcar / CSI volume to avoid downloading tens of gigabytes from object storage on every pod scale-out.
3. **KEDA `ScaledObject`**: Scales the Argo `Rollout` based on **vLLM request queue depth** (`vllm:num_requests_waiting`) and **KV-cache saturation** (`vllm:gpu_cache_usage_perc`) scraped by Prometheus.
4. **Argo Rollouts + Gateway API**: Shifts inference traffic incrementally (5% -> 25% -> 100%) across `HTTPRoute` backends while evaluating TTFT p95, Inter-Token Latency (ITL) p99, and HTTP 5xx rates.

```yaml
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: gpu-inference
spec:
  template:
    metadata:
      labels:
        workload-type: llm-inference
    spec:
      requirements:
        - key: karpenter.sh/capacity-type
          operator: In
          values: ["on-demand"]
        - key: node.kubernetes.io/instance-type
          operator: In
          values: ["g6.xlarge", "g6.2xlarge"]
      taints:
        - key: nvidia.com/gpu
          value: "true"
          effect: NoSchedule
  disruption:
    consolidationPolicy: WhenEmpty
    consolidateAfter: 5m
  limits:
    nvidia.com/gpu: "16"
```

## Queue-Depth and KV-Cache Autoscaling with KEDA

Standard HorizontalPodAutoscaler (HPA) CPU targets are useless for GPU inference because the CPU sits idle while the GPU executes matrix multiplications. Even raw GPU utilization (`DCGM_FI_DEV_GPU_UTIL`) stays near 95% during normal continuous batching. Instead, scale on **pending requests waiting for KV-cache blocks** and **KV-cache memory pressure**:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: vllm-llama-autoscaler
  namespace: inference
spec:
  scaleTargetRef:
    apiVersion: argoproj.io/v1alpha1
    kind: Rollout
    name: vllm-llama3-8b
  pollingInterval: 15
  cooldownPeriod: 300
  minReplicaCount: 2
  maxReplicaCount: 12
  advanced:
    horizontalPodAutoscalerConfig:
      behavior:
        scaleUp:
          stabilizationWindowSeconds: 0
          policies:
            - type: Pods
              value: 2
              periodSeconds: 30
        scaleDown:
          stabilizationWindowSeconds: 300
          policies:
            - type: Pods
              value: 1
              periodSeconds: 120
  triggers:
    - type: prometheus
      metadata:
        serverAddress: http://prometheus-operated.monitoring.svc:9090
        query: sum(vllm:num_requests_waiting{namespace="inference",rollout="vllm-llama3-8b"})
        threshold: "4"
    - type: prometheus
      metadata:
        serverAddress: http://prometheus-operated.monitoring.svc:9090
        query: avg(vllm:gpu_cache_usage_perc{namespace="inference",rollout="vllm-llama3-8b"})
        threshold: "0.80"
```

> [!IMPORTANT]
> Set `scaleTargetRef.apiVersion: argoproj.io/v1alpha1` and `kind: Rollout` in KEDA—never target the underlying `ReplicaSet`. During a canary update, Argo Rollouts coordinates replica scaling between stable and canary pods; targeting a `ReplicaSet` directly causes KEDA and Rollouts to fight over replica counts.

## Progressive Delivery with Argo Rollouts and Gateway API

When rolling out a new vLLM engine version or FP8 quantized weights, Argo Rollouts splits traffic via the Gateway API `HTTPRoute` plugin and runs continuous `AnalysisTemplate` checks against Prometheus. Notice the `startupProbe` with a generous `failureThreshold` so large model loads are not killed by `livenessProbe`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: vllm-llama3-8b
  namespace: inference
spec:
  revisionHistoryLimit: 3
  selector:
    matchLabels:
      app: vllm-llama3-8b
  template:
    metadata:
      labels:
        app: vllm-llama3-8b
    spec:
      tolerations:
        - key: nvidia.com/gpu
          operator: Exists
          effect: NoSchedule
      containers:
        - name: vllm
          image: ghcr.io/org/vllm-serving@sha256:4b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c
          args:
            - "--model=/models/llama3-8b-instruct"
            - "--quantization=fp8"
            - "--max-model-len=8192"
            - "--gpu-memory-utilization=0.90"
          ports:
            - name: http
              containerPort: 8000
          resources:
            limits:
              nvidia.com/gpu: "1"
              memory: 24Gi
            requests:
              cpu: "4"
              memory: 16Gi
          startupProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 5
            failureThreshold: 36 # Allows up to 180s for weight loading
          readinessProbe:
            httpGet:
              path: /health
              port: http
            periodSeconds: 10
          volumeMounts:
            - name: shm
              mountPath: /dev/shm
            - name: model-cache
              mountPath: /models
              readOnly: true
      volumes:
        - name: shm
          emptyDir:
            medium: Memory
            sizeLimit: 8Gi
        - name: model-cache
          hostPath:
            path: /mnt/nvme/models
            type: Directory
  strategy:
    canary:
      canaryService: vllm-llama3-8b-canary
      stableService: vllm-llama3-8b-stable
      dynamicStableScale: true
      trafficRouting:
        plugins:
          argoproj-labs/gatewayAPI:
            httpRoute: vllm-inference-route
            namespace: inference
      steps:
        - setCanaryScale:
            replicas: 1
        - setWeight: 5
        - pause: { duration: 3m }
        - analysis:
            templates:
              - templateName: llm-inference-slo
            args:
              - name: service-name
                value: vllm-llama3-8b-canary
        - setWeight: 25
        - pause: { duration: 5m }
        - analysis:
            templates:
              - templateName: llm-inference-slo
            args:
              - name: service-name
                value: vllm-llama3-8b-canary
        - setWeight: 100
```

## Automated SLI Gating with `AnalysisTemplate`

The `AnalysisTemplate` enforces strict inference latency and reliability SLOs. If TTFT p95 exceeds `400ms` or 5xx error rates exceed `1%`, Argo Rollouts aborts the canary and shifts `HTTPRoute` weight back to `100%` stable:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: llm-inference-slo
  namespace: inference
spec:
  args:
    - name: service-name
  metrics:
    - name: ttft-p95-seconds
      interval: 1m
      count: 3
      failureLimit: 1
      successCondition: result[0] <= 0.40
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            histogram_quantile(0.95,
              sum(rate(vllm:time_to_first_token_seconds_bucket{service="{{args.service-name}}"}[2m])) by (le)
            )
    - name: http-5xx-ratio
      interval: 1m
      count: 3
      failureLimit: 0
      successCondition: result[0] <= 0.01
      provider:
        prometheus:
          address: http://prometheus-operated.monitoring.svc:9090
          query: |
            sum(rate(http_requests_total{service="{{args.service-name}}",status=~"5.."}[2m]))
            /
            clamp_min(sum(rate(http_requests_total{service="{{args.service-name}}"}[2m])), 1)
```

## Verification and Failure Modes

Inspect live canary progression, weights, and `AnalysisRun` metrics via the Argo Rollouts CLI:

```bash
kubectl argo rollouts get rollout vllm-llama3-8b -n inference --watch
```

| Failure Mode | Root Cause | Production Mitigation |
| :--- | :--- | :--- |
| VRAM exhaustion during canary overlap | Adding canary GPU pods exceeds `NodePool` GPU quota before stable pods scale down | Use `setCanaryScale.replicas: 1` for the initial 5% step and keep at least 1 spare GPU node headroom in Karpenter |
| Pod killed mid-weight-load | `livenessProbe` fires while model weights are still loading from NVMe | Configure `startupProbe` with `failureThreshold: 36` (`180s`) before `livenessProbe`/`readinessProbe` begin |
| `/dev/shm` bus error (`SIGBUS`) | PyTorch NCCL tensor-parallelism exhausts default 64MB `/dev/shm` | Mount a memory-backed `emptyDir` at `/dev/shm` sized to `8Gi` or higher |
| Canary passes with zero traffic | Low-traffic window yields `NaN` from `histogram_quantile` | Wrap denominators with `clamp_min(..., 1)` and verify minimum request rate in a prerequisite metric |
