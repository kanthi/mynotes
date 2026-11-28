---
title: 'Project: Zero-Downtime ECS-to-EKS Migration, Karpenter & BYOC Portal'
---

# Project: Zero-Downtime ECS-to-EKS Migration, Karpenter & BYOC Portal

This capstone builds a complete multi-root **OpenTofu 1.13.2** platform covering three connected milestones: provisioning an EKS cluster with **Karpenter** autoscaling, OIDC Workload Identity (IRSA/Pod Identity), and **Vault/OpenBao External Secrets**; shifting live production traffic from ECS/Docker Compose to Kubernetes with **zero dropped requests** via weighted ALB/DNS routing; and packaging a **Day-0 to Day-2 Self-Service BYOC (Bring Your Own Cloud) Portal** driven by OpenTofu, Helm, and GitHub Actions `workflow_dispatch` with clean teardown.

## Architecture and Root Separation

Follow the blast-radius boundaries from [Enterprise-Scale Patterns](14-enterprise-patterns.md) and [State Recovery, Splitting, and Multi-Root Orchestration](../04-composition/11-state-recovery-and-orchestration.md) by splitting the estate into four roots:

```text
byoc-eks-platform/
├── modules/
│   ├── vpc/
│   ├── eks-karpenter/
│   └── ingress-shift/
└── roots/
    ├── 01-network/          # VPC, private/public subnets, NAT, Karpenter discovery tags
    ├── 02-eks-core/         # EKS control plane, Pod Identity, Karpenter controller + NodePool
    ├── 03-traffic-shift/    # ALB weighted target groups (ECS <-> EKS) + Route53 failover
    └── 04-byoc-tenant/      # Parameterized per-customer root invoked by workflow_dispatch
```

## Milestone 1: EKS Cluster, Karpenter IAM, and Secrets Integration

### VPC Subnet Tagging for Karpenter Discovery (`modules/vpc/main.tf`)

Karpenter discovers subnets and security groups by tag rather than hardcoded IDs. Keep tags consistent across `01-network`:

```hcl
terraform {
  required_version = "~> 1.13.0"
}

resource "aws_subnet" "private" {
  for_each = var.private_subnets

  vpc_id            = aws_vpc.main.id
  cidr_block        = each.value.cidr
  availability_zone = each.value.az

  tags = merge(var.common_tags, {
    Name                     = "${var.cluster_name}-private-${each.key}"
    "kubernetes.io/role/internal-elb" = "1"
    "karpenter.sh/discovery" = var.cluster_name
  })
}
```

### EKS Core + Karpenter Helm Release (`roots/02-eks-core/main.tf`)

Provision the EKS cluster with an initial small managed node group solely for critical system add-ons (`coredns`, `karpenter`), while application pods schedule onto Karpenter-managed Spot and On-Demand nodes:

```hcl
terraform {
  required_version = "~> 1.13.0"
  required_providers {
    aws        = { source = "hashicorp/aws", version = "~> 5.80" }
    helm       = { source = "hashicorp/helm", version = "~> 2.17" }
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 2.35" }
  }
}

resource "aws_eks_cluster" "this" {
  name     = var.cluster_name
  role_arn = aws_iam_role.cluster.arn
  version  = "1.31"

  vpc_config {
    subnet_ids              = var.private_subnet_ids
    endpoint_private_access = true
    endpoint_public_access  = true
  }

  access_config {
    authentication_mode = "API_AND_CONFIG_MAP"
  }
}

resource "helm_release" "karpenter" {
  namespace        = "kube-system"
  name             = "karpenter"
  repository       = "oci://public.ecr.aws/karpenter"
  chart            = "karpenter"
  version          = "1.1.1"
  wait             = true

  set {
    name  = "settings.clusterName"
    value = aws_eks_cluster.this.name
  }
  set {
    name  = "settings.interruptionQueue"
    value = aws_sqs_queue.karpenter_interruption.name
  }
  set {
    name  = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    value = aws_iam_role.karpenter_controller.arn
  }
}
```

### Karpenter `NodePool` and `EC2NodeClass`

Apply the `EC2NodeClass` and `NodePool` manifests via `kubernetes_manifest` (or Argo CD/Flux once the cluster is bootstrapped as discussed in [CI/CD Integration and GitOps](13-cicd-gitops.md)):

```yaml
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: general-purpose
spec:
  limits:
    cpu: "200"
    memory: 800Gi
  template:
    spec:
      nodeClassRef:
        group: karpenter.k8s.aws
        kind: EC2NodeClass
        name: default
      requirements:
        - key: karpenter.sh/capacity-type
          operator: In
          values: ["spot", "on-demand"]
        - key: kubernetes.io/arch
          operator: In
          values: ["amd64", "arm64"]
        - key: karpenter.k8s.aws/instance-category
          operator: In
          values: ["c", "m", "r"]
  disruption:
    consolidationPolicy: WhenEmptyOrUnderutilized
    consolidateAfter: 60s
```

### External Secrets Operator With Vault / OpenBao OIDC

Bind the Kubernetes ServiceAccount to an OpenBao or HashiCorp Vault Kubernetes auth role so secrets never pass through `terraform.tfstate`:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ClusterSecretStore
metadata:
  name: openbao-prod
spec:
  provider:
    vault:
      server: "https://bao.internal.example.net"
      path: "kv"
      version: "v2"
      auth:
        kubernetes:
          mountPath: "kubernetes"
          role: "eks-app-reader"
          serviceAccountRef:
            name: "external-secrets"
            namespace: "external-secrets"
```

## Milestone 2: Zero-Downtime Weighted Traffic Shifting

Shift production requests gradually between the legacy ECS target group and the new EKS ALB target group without recreating the listener rule (`roots/03-traffic-shift/main.tf`):

```hcl
variable "eks_traffic_weight" {
  description = "Percentage (0-100) of live traffic routed to EKS."
  type        = number
  default     = 0

  validation {
    condition     = var.eks_traffic_weight >= 0 && var.eks_traffic_weight <= 100
    error_message = "eks_traffic_weight must be between 0 and 100."
  }
}

resource "aws_lb_listener_rule" "weighted_migration" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 100

  condition {
    host_header {
      values = ["api.example.net"]
    }
  }

  action {
    type = "forward"
    forward {
      target_group {
        arn    = var.ecs_target_group_arn
        weight = 100 - var.eks_traffic_weight
      }
      target_group {
        arn    = var.eks_target_group_arn
        weight = var.eks_traffic_weight
      }
      stickiness {
        enabled  = false
        duration = 1
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.eks_target_group_healthy_hosts >= 2 || var.eks_traffic_weight == 0
      error_message = "Refusing to shift traffic to EKS while fewer than 2 healthy targets exist."
    }
  }
}
```

```text
DNS / ALB Weighted Target Group
   ├── 100% -> Legacy ECS Service  --->  90%  --->  50%  --->  0% (decommission)
   └──   0% -> EKS Service (Karpenter + HPA) ---> 10%  ---> 50% ---> 100%
```

Promote weights in four reviewed commits: `0 -> 10 -> 50 -> 100`. If error budgets spike during `10%` or `50%`, revert the variable in one PR or run `tofu apply -var="eks_traffic_weight=0"` to drain EKS instantly without tearing down pods.

## Milestone 3: Day-0 to Day-2 Self-Service BYOC Portal

Package `roots/04-byoc-tenant/` so customer environments provision into isolated state keys (`byoc/<tenant_id>/terraform.tfstate`) via GitHub Actions `workflow_dispatch`:

```yaml
# .github/workflows/byoc-portal.yml
name: BYOC Tenant Provisioner
on:
  workflow_dispatch:
    inputs:
      tenant_id:
        description: "Lowercase slug (e.g. acme-eu)"
        required: true
      action:
        type: choice
        options: [plan, apply, destroy]
        default: plan
      customer_role_arn:
        description: "Cross-account IAM role ARN in customer AWS account"
        required: true

permissions:
  id-token: write
  contents: read

jobs:
  run:
    runs-on: ubuntu-latest
    environment: ${{ inputs.action == 'destroy' && 'byoc-destroy-approval' || 'byoc-provision' }}
    steps:
      - uses: actions/checkout@v4
      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.13.2
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ inputs.customer_role_arn }}
          aws-region: eu-west-1
      - name: Init tenant state
        working-directory: roots/04-byoc-tenant
        run: |
          tofu init \
            -backend-config="bucket=platform-byoc-state" \
            -backend-config="key=tenants/${{ inputs.tenant_id }}/terraform.tfstate" \
            -backend-config="region=eu-west-1" \
            -backend-config="use_lockfile=true"
      - name: Execute ${{ inputs.action }}
        working-directory: roots/04-byoc-tenant
        run: |
          if [ "${{ inputs.action }}" = "plan" ]; then
            tofu plan -var="tenant_id=${{ inputs.tenant_id }}" -no-color
          elif [ "${{ inputs.action }}" = "apply" ]; then
            tofu apply -auto-approve -var="tenant_id=${{ inputs.tenant_id }}"
          else
            tofu destroy -auto-approve -var="tenant_id=${{ inputs.tenant_id }}"
          fi
```

> [!WARNING]
> Before running `tofu destroy` on a BYOC tenant, verify that Kubernetes `LoadBalancer` Services and Karpenter-provisioned EC2 instances have drained first (for instance by running a pre-destroy step that deletes tenant Helm releases so the cloud controller manager cleans up ENIs and ALBs before `01-network` deletes the VPC).

## Acceptance Drills and Verification

1. **Zero-downtime shift drill:** Start a synthetic load generator (`hey -z 120s -q 50 https://api.example.net/healthz`), step `eks_traffic_weight` through `0 -> 10 -> 50 -> 100`, and verify `0` HTTP 5xx responses and p99 latency within SLO.
2. **Karpenter consolidation drill:** Scale the EKS Deployment down by 70% (`kubectl scale deploy api --replicas=3`) and verify within 90 seconds that Karpenter drains and terminates underutilized Spot/On-Demand nodes while PDBs prevent simultaneous pod evictions.
3. **BYOC lifecycle & clean teardown drill:** Trigger `workflow_dispatch` with `tenant_id=drill-01` and `action=apply`, confirm the EKS endpoint passes health checks, then run `action=destroy` and verify `tofu state list` is empty and AWS Resource Explorer shows zero orphaned ENIs, security groups, or EBS volumes for `drill-01`.
