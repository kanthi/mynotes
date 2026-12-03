---
title: 'Project: Zero-Downtime ECS-to-EKS Migration, Karpenter & BYOC Portal'
---

# Project: Zero-Downtime ECS-to-EKS Migration, Karpenter & BYOC Portal

Migrating stateful and high-throughput microservices from Amazon ECS to Amazon EKS cannot be done as a big-bang cutover without risking dropped connections, cold-start autoscaling lag, or DNS caching outages. At the same time, enterprise SaaS platforms increasingly offer Bring-Your-Own-Cloud (BYOC) deployments where the control plane provisions the exact same EKS + Karpenter stack inside a customer-owned AWS account. This project implements both: a zero-downtime weighted cutover from ECS to EKS 1.32+ with Karpenter v1, and a multi-tenant BYOC onboarding architecture with strict cross-account security boundaries.

## Architecture Overview

The migration uses a **parallel-run strangler pattern** behind a shared Application Load Balancer (or Route53 weighted records) so traffic shifts incrementally (`100/0` -> `95/5` -> `50/50` -> `0/100`) while ECS and EKS share the same VPC and RDS/ElastiCache data plane:

```text
                       ┌──────────────────────────┐
                       │   Route53 / CloudFront   │
                       └────────────┬─────────────┘
                                    │
                       ┌────────────▼─────────────┐
                       │   Shared Edge ALB (443)  │
                       └──┬────────────────────┬──┘
             weight: ecs  │                    │ weight: eks
               ┌──────────▼─────────┐ ┌────────▼───────────┐
               │ ECS Target Group   │ │ EKS IP TargetGroup │
               │ (Legacy Fargate)   │ │ (AWS LB Controller)│
               └──────────┬─────────┘ └────────┬───────────┘
                          │                    │
                          └─────────┬──────────┘
                                    ▼
                        Shared Aurora & ElastiCache
```

For BYOC customers, a self-service portal collects the customer's AWS Account ID, generates a unique `ExternalId`, and triggers an OpenTofu pipeline that assumes a customer-provisioned bootstrap role to deploy the EKS + Karpenter data plane into their account while keeping state encrypted in the vendor's control plane.

## Phase 1: EKS Cluster, Pod Identity, and Karpenter v1 Foundation

Modern EKS deployments replace legacy IRSA OIDC annotations with **EKS Pod Identity** (`eks-pod-identity-agent`) and deploy **Karpenter v1.x** (`NodePool` and `EC2NodeClass` CRDs) for sub-minute bin-packing and Spot-to-On-Demand fallback.

```hcl
# modules/eks-platform/main.tf
terraform {
  required_version = ">= 1.10.0"
  required_providers {
    aws = {
      source  = "registry.opentofu.org/hashicorp/aws"
      version = "~> 5.80"
    }
    helm = {
      source  = "registry.opentofu.org/hashicorp/helm"
      version = "~> 2.17"
    }
    kubectl = {
      source  = "registry.opentofu.org/alekc/kubectl"
      version = "~> 2.1"
    }
  }
}

module "eks" {
  source  = "registry.opentofu.org/terraform-aws-modules/eks/aws"
  version = "~> 20.31"

  cluster_name                   = var.cluster_name
  cluster_version                = "1.32"
  cluster_endpoint_public_access = false
  vpc_id                         = var.vpc_id
  subnet_ids                     = var.private_subnet_ids

  enable_cluster_creator_admin_permissions = true

  cluster_addons = {
    coredns                = { most_recent = true }
    kube-proxy             = { most_recent = true }
    vpc-cni                = { most_recent = true }
    eks-pod-identity-agent = { most_recent = true }
  }

  # Minimal managed node group solely for Karpenter controller & CoreDNS
  eks_managed_node_groups = {
    system = {
      instance_types = ["m6i.large", "m6a.large"]
      min_size       = 2
      max_size       = 4
      desired_size   = 2
      taints = {
        critical = {
          key    = "CriticalAddonsOnly"
          value  = "true"
          effect = "NO_SCHEDULE"
        }
      }
    }
  }

  node_security_group_tags = {
    "karpenter.sh/discovery" = var.cluster_name
  }
}

module "karpenter" {
  source  = "registry.opentofu.org/terraform-aws-modules/eks/aws//modules/karpenter"
  version = "~> 20.31"

  cluster_name          = module.eks.cluster_name
  enable_pod_identity   = true
  create_pod_identity_association = true

  # Grant Spot & EC2 Fleet permissions to Karpenter node role
  node_iam_role_additional_policies = {
    AmazonSSMManagedInstanceCore = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
  }
}

resource "helm_release" "karpenter" {
  namespace        = "kube-system"
  name             = "karpenter"
  repository       = "oci://public.ecr.aws/karpenter"
  chart            = "karpenter"
  version          = "1.2.1"
  wait             = true

  values = [
    yamlencode({
      settings = {
        clusterName       = module.eks.cluster_name
        clusterEndpoint   = module.eks.cluster_endpoint
        interruptionQueue = module.karpenter.queue_name
      }
      tolerations = [
        {
          key      = "CriticalAddonsOnly"
          operator = "Exists"
        }
      ]
    })
  ]
}
```

> [!IMPORTANT]
> Always pin Karpenter's controller pods onto a dedicated `system` managed node group with a `CriticalAddonsOnly` taint. If Karpenter schedules itself onto a Karpenter-provisioned Spot node, a Spot interruption can terminate the controller while it is trying to replace capacity.

### Karpenter v1 `NodePool` and `EC2NodeClass`

Define a `NodePool` that prefers Spot capacity for stateless microservices, falls back to On-Demand automatically if Spot pools are exhausted, and consolidates underutilized nodes after 60 seconds:

```hcl
# modules/eks-platform/karpenter-pools.tf
resource "kubectl_manifest" "karpenter_node_class" {
  yaml_body = yamlencode({
    apiVersion = "karpenter.k8s.aws/v1"
    kind       = "EC2NodeClass"
    metadata = {
      name = "default"
    }
    spec = {
      role = module.karpenter.node_iam_role_name
      amiSelectorTerms = [
        { alias = "bottlerocket@latest" }
      ]
      subnetSelectorTerms = [
        { tags = { "karpenter.sh/discovery" = var.cluster_name } }
      ]
      securityGroupSelectorTerms = [
        { tags = { "karpenter.sh/discovery" = var.cluster_name } }
      ]
      blockDeviceMappings = [
        {
          deviceName = "/dev/xvda"
          ebs = {
            volumeSize = "40Gi"
            volumeType = "gp3"
            encrypted  = true
          }
        }
      ]
    }
  })

  depends_on = [helm_release.karpenter]
}

resource "kubectl_manifest" "karpenter_node_pool" {
  yaml_body = yamlencode({
    apiVersion = "karpenter.sh/v1"
    kind       = "NodePool"
    metadata = {
      name = "general-compute"
    }
    spec = {
      template = {
        spec = {
          nodeClassRef = {
            group = "karpenter.k8s.aws"
            kind  = "EC2NodeClass"
            name  = "default"
          }
          expireAfter = "720h"
          requirements = [
            {
              key      = "karpenter.sh/capacity-type"
              operator = "In"
              values   = ["spot", "on-demand"]
            },
            {
              key      = "karpenter.k8s.aws/instance-category"
              operator = "In"
              values   = ["c", "m", "r"]
            },
            {
              key      = "karpenter.k8s.aws/instance-generation"
              operator = "Gt"
              values   = ["5"]
            }
          ]
        }
      }
      limits = {
        cpu    = "200"
        memory = "800Gi"
      }
      disruption = {
        consolidationPolicy = "WhenEmptyOrUnderutilized"
        consolidateAfter    = "60s"
      }
    }
  })

  depends_on = [kubectl_manifest.karpenter_node_class]
}
```

## Phase 2: Zero-Downtime Weighted Cutover from ECS to EKS

Instead of flipping DNS TTLs—which clients and recursive resolvers frequently ignore—attach both the existing ECS target group and the new EKS `ip`-mode target group (managed by AWS Load Balancer Controller's `TargetGroupBinding`) to the same ALB listener rule using weighted forward actions:

```hcl
# envs/prod/traffic-shift/main.tf
variable "traffic_split" {
  description = "Percentage weights for zero-downtime ECS-to-EKS cutover"
  type = object({
    ecs = number
    eks = number
  })
  default = {
    ecs = 100
    eks = 0
  }

  validation {
    condition     = var.traffic_split.ecs + var.traffic_split.eks == 100
    error_message = "Traffic split weights for ecs and eks must sum to 100."
  }
}

resource "aws_lb_listener_rule" "api_weighted_cutover" {
  listener_arn = data.aws_lb_listener.https.arn
  priority     = 100

  action {
    type = "forward"
    forward {
      target_group {
        arn    = data.aws_lb_target_group.ecs_api.arn
        weight = var.traffic_split.ecs
      }
      target_group {
        arn    = data.aws_lb_target_group.eks_api.arn
        weight = var.traffic_split.eks
      }
      stickiness {
        enabled  = false
        duration = 1
      }
    }
  }

  condition {
    host_header {
      values = ["api.acme.internal"]
    }
  }
}
```

### Cutover Execution Sequence

1. **Pre-warm EKS**: Deploy workloads to EKS with `traffic_split = { ecs = 100, eks = 0 }`. Verify `TargetGroupBinding` health checks are `healthy` and Karpenter has provisioned initial nodes.
2. **Canary (`95 / 5`)**: Open a PR changing `traffic_split = { ecs = 95, eks = 5 }`. Monitor p99 latency, 5xx rates, and database connection pool usage for 30 minutes.
3. **Progressive Shift (`50 / 50` -> `0 / 100`)**: Incrementally shift weight to EKS. Keep ECS tasks running at minimum capacity for 24 hours at `0 / 100` so an instant rollback only requires reverting `traffic_split` to `{ ecs = 100, eks = 0 }`.
4. **Decommission ECS**: Once EKS has carried 100% of production traffic cleanly, remove the ECS target group from `forward` and destroy the ECS service via a separate PR.

## Phase 3: BYOC Onboarding Portal Architecture

In a BYOC model, your SaaS control plane provisions the `eks-platform` module inside **each customer's AWS account**. Never ask customers to paste static IAM access keys into your portal. Instead, generate a one-click CloudFormation / OpenTofu bootstrap template for the customer that creates a cross-account IAM role restricted by a unique `ExternalId` (preventing confused-deputy attacks):

```hcl
# byoc-customer-bootstrap/main.tf (executed in customer's AWS account)
variable "vendor_control_plane_account_id" {
  type = string
}

variable "customer_external_id" {
  type      = string
  sensitive = true
}

data "aws_iam_policy_document" "byoc_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${var.vendor_control_plane_account_id}:role/byoc-tofu-runner"]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = [var.customer_external_id]
    }
  }
}

resource "aws_iam_role" "byoc_deploy" {
  name               = "AcmeBYOCProvisionerRole"
  assume_role_policy = data.aws_iam_policy_document.byoc_trust.json
}
```

In the vendor's control plane, each onboarded tenant gets an isolated state key (`s3://vendor-byoc-state/tenants/<tenant_id>/eks.tfstate`) encrypted with the vendor's KMS key, and a parameterized OpenTofu run passes the tenant's `role_arn` and `external_id` via `ephemeral` or environment-injected variables:

```hcl
# byoc-runner/provider.tf
variable "tenant_role_arn" {
  type = string
}

variable "tenant_external_id" {
  type      = string
  ephemeral = true
}

provider "aws" {
  region = var.tenant_region

  assume_role {
    role_arn     = var.tenant_role_arn
    external_id  = var.tenant_external_id
    session_name = "acme-byoc-${var.tenant_id}"
  }
}
```

Using `ephemeral = true` (OpenTofu 1.10+) ensures `tenant_external_id` is available during `AssumeRole` in memory without ever being persisted to the tenant's state file.

## Verification and Failure-Mode Analysis

### Verification Checklist

- Confirm `kubectl get nodes -l karpenter.sh/nodepool=general-compute` scales up within 45–60 seconds when a deployment scales replicas above existing capacity.
- Verify `aws elbv2 describe-target-health` shows 100% healthy targets in both ECS and EKS target groups before shifting weight above `0`.
- Test rollback by setting `traffic_split = { ecs = 100, eks = 0 }` and confirming `tofu apply` completes in under 15 seconds with zero dropped HTTP requests.

### Common Failure Modes

1. **PodDisruptionBudgets (PDBs) Blocking Karpenter Consolidation**: A `minAvailable: 100%` PDB prevents Karpenter from draining underutilized nodes, causing runaway EC2 spend. Configure `maxUnavailable: 1` or `minAvailable: 50%` on multi-replica services.
2. **Security Group Rules Missing Between EKS Nodes and RDS**: ECS tasks used the ECS security group to reach Aurora (`5432`). If you forget to add the EKS node security group (or `karpenter.sh/discovery` SG) to RDS ingress *before* shifting `5%` weight, all EKS Canary requests fail with connection timeouts. Validate connectivity from a test pod before shifting any traffic.
3. **Confused-Deputy Cross-Account Access in BYOC**: Omitting `sts:ExternalId` from the customer trust policy allows any other tenant who guesses the vendor runner ARN and another tenant's role ARN to trigger deployments into the wrong customer account. Always generate a cryptographically random `ExternalId` per tenant and enforce it in the IAM trust policy.
