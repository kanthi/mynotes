---
title: '102j. Project: Go Kubernetes GPU Scheduling Operator'
---

# Project: Go Kubernetes GPU Scheduling Operator

Build a production **Kubernetes Operator** in Go using **Kubebuilder / `controller-runtime`** that reconciles an `InferenceJob` Custom Resource Definition (CRD), pairs it with **mutating and validating admission webhooks**, enforces per-namespace **GPU quota limits (`nvidia.com/gpu`)**, and automatically reconciles tenant-isolated **`NetworkPolicy`** rules and Pod `Job`/`Deployment` resources.

## Architecture

```text
kubectl apply -f inferencejob.yaml
        │
        ▼  Admission Webhook (Mutating + Validating)
           ├── Default tolerations/nodeSelector for GPU pools
           └── Reject if requested GPUs exceed namespace GPUQuota or missing NetworkPolicy mode
        │
        ▼  InferenceJobReconciler (Kubebuilder / controller-runtime)
           ├── Ensure default-deny + allowlisted egress NetworkPolicy
           ├── Reconcile batch/v1 Job (or PodGroup) with nvidia.com/gpu limits & requests
           ├── Track GPU allocation status & Prometheus gauge metrics
           └── Finalizer cleanup on deletion
```

## Step 1: `InferenceJob` CRD Types (`api/v1alpha1/inferencejob_types.go`)

Define typed fields for GPU count, GPU model class, model image, and egress policy, using Kubebuilder validation markers so malformed specs fail fast at the API server:

```go
package v1alpha1

import (
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
)

type InferenceJobSpec struct {
	// +kubebuilder:validation:Minimum=1
	// +kubebuilder:validation:Maximum=8
	GPUs int32 `json:"gpus"`

	// +kubebuilder:validation:Enum=L4;A100;H100
	GPUClass string `json:"gpuClass"`

	// +kubebuilder:validation:MinLength=1
	Image string `json:"image"`

	// +kubebuilder:default=false
	AllowPublicEgress bool `json:"allowPublicEgress,omitempty"`
}

type InferenceJobStatus struct {
	Phase         string `json:"phase,omitempty"`
	AllocatedGPUs int32  `json:"allocatedGpus,omitempty"`
}

// +kubebuilder:object:root=true
// +kubebuilder:subresource:status
// +kubebuilder:printcolumn:name="GPUs",type=integer,JSONPath=`.spec.gpus`
// +kubebuilder:printcolumn:name="Class",type=string,JSONPath=`.spec.gpuClass`
// +kubebuilder:printcolumn:name="Phase",type=string,JSONPath=`.status.phase`
type InferenceJob struct {
	metav1.TypeMeta   `json:",inline"`
	metav1.ObjectMeta `json:"metadata,omitempty"`

	Spec   InferenceJobSpec   `json:"spec,omitempty"`
	Status InferenceJobStatus `json:"status,omitempty"`
}
```

## Step 2: Validating Webhook for Namespace GPU Quotas

Check aggregate active `InferenceJob` GPU allocations in the target namespace before admitting a new job so a single team cannot starve the cluster GPU pool:

```go
package v1alpha1

import (
	"context"
	"fmt"

	"k8s.io/apimachinery/pkg/runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/webhook/admission"
)

const defaultNamespaceGPULimit int32 = 8

type InferenceJobValidator struct {
	Client client.Client
}

func (v *InferenceJobValidator) ValidateCreate(ctx context.Context, obj runtime.Object) (admission.Warnings, error) {
	job := obj.(*InferenceJob)

	var existing InferenceJobList
	if err := v.Client.List(ctx, &existing, client.InNamespace(job.Namespace)); err != nil {
		return nil, fmt.Errorf("list inference jobs: %w", err)
	}

	var used int32
	for _, item := range existing.Items {
		if item.DeletionTimestamp == nil {
			used += item.Spec.GPUs
		}
	}

	if used+job.Spec.GPUs > defaultNamespaceGPULimit {
		return nil, fmt.Errorf(
			"namespace %q GPU quota exceeded: requested=%d in_use=%d limit=%d",
			job.Namespace, job.Spec.GPUs, used, defaultNamespaceGPULimit,
		)
	}
	return nil, nil
}
```

## Step 3: Reconciling `NetworkPolicy` and GPU Pod Specs

In `Reconcile()`, stamp the `NetworkPolicy` before creating or updating the workload `batchv1.Job` so no GPU pod ever boots without isolation:

```go
func (r *InferenceJobReconciler) reconcileNetworkPolicy(ctx context.Context, job *v1alpha1.InferenceJob) error {
	np := &netv1.NetworkPolicy{
		ObjectMeta: metav1.ObjectMeta{
			Name:      job.Name + "-netpol",
			Namespace: job.Namespace,
		},
	}

	_, err := controllerutil.CreateOrUpdate(ctx, r.Client, np, func() error {
		if err := controllerutil.SetControllerReference(job, np, r.Scheme); err != nil {
			return err
		}
		egressRules := []netv1.NetworkPolicyEgressRule{
			{
				// Always allow cluster DNS
				Ports: []netv1.NetworkPolicyPort{
					{Protocol: ptr.To(corev1.ProtocolUDP), Port: ptr.To(intstr.FromInt32(53))},
				},
			},
		}
		if job.Spec.AllowPublicEgress {
			egressRules = append(egressRules, netv1.NetworkPolicyEgressRule{})
		}
		np.Spec = netv1.NetworkPolicySpec{
			PodSelector: metav1.LabelSelector{
				MatchLabels: map[string]string{"inferencejob": job.Name},
			},
			PolicyTypes: []netv1.PolicyType{netv1.PolicyTypeIngress, netv1.PolicyTypeEgress},
			Egress:      egressRules,
		}
		return nil
	})
	return err
}
```

> [!IMPORTANT]
> Set `nvidia.com/gpu` equally in both `resources.Requests` and `resources.Limits`. Kubernetes device plugins do not support fractional or burstable GPU limits on standard device resources unless backed by MIG or DRA claims.

## Acceptance Drills

- Run `make test` with `envtest` (`sigs.k8s.io/controller-runtime/pkg/envtest`) covering valid creation, `GPUQuota` rejection at the validating webhook, and `OwnerReference` garbage collection.
- Apply two `InferenceJob` manifests totaling `6` GPUs in a namespace capped at `8`, then apply a third requesting `4` GPUs and confirm the admission webhook rejects it cleanly with a quota error.
- Verify each reconciled pod inherits the matching `NetworkPolicy` (`kubectl describe netpol`) and schedules with `nodeSelector: {"accelerator": "<gpuClass>"}`.
