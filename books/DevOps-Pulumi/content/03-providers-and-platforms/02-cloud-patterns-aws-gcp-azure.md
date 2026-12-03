---
title: 'Cloud Composition Patterns across AWS, GCP, and Azure'
---

# Cloud Composition Patterns across AWS, GCP, and Azure

Putting every VPC, Kubernetes cluster, IAM role, database, and microservice into a single Pulumi stack creates a fragile bottleneck. As resource counts pass a few hundred, `pulumi preview` slows down, unrelated teams block each other on state locks, and a typo in an application deployment runs with the same administrative IAM privileges required to modify core networking. Production cloud architectures split infrastructure into layered stacks connected by explicit `StackReference` contracts and isolated `Provider` instances.

![Three-layer cloud architecture separating Foundation networking and KMS, Platform clusters and identity, and Workload applications via StackReference.](../../images/diagram-pulumi-cloud-patterns.svg)

## The Three-Layer Stack Architecture

Separating infrastructure by **rate of change**, **ownership**, and **blast radius** yields three distinct stack layers:

1. **Foundation (`foundation/<env>`):** Core networking (VPC/VNet, subnets, NAT gateways, transit routing), DNS zones, KMS encryption keys, and central audit logging. Owned by cloud security and networking teams; changes infrequently.
2. **Platform (`platform/<env>`):** Shared compute and data planes—EKS/GKE/AKS clusters, managed databases, container registries, ingress controllers, and workload identity bindings. Owned by platform engineering; consumes Foundation outputs.
3. **Workloads (`workloads/<app>-<env>`):** Application-specific buckets, queues, secrets, and Kubernetes deployments. Owned by product teams; deploys multiple times per day and consumes Platform outputs.

### Designing `StackReference` Contracts

`pulumi.StackReference` reads exported outputs from an upstream stack's state without coupling the two stacks' lifecycles. To keep layers decoupled, treat exported outputs as a **versioned API contract**:

- Export stable, structured primitives (`vpc_id`, `private_subnet_ids`, `cluster_name`, `oidc_provider_arn`) rather than dumping entire resource objects.
- Use `require_output("key")` for mandatory contract fields so missing upstream exports fail fast during `pulumi preview` instead of propagating `None` downstream.
- Use `get_output("key")` only for genuinely optional fields with safe defaults.

```python
import pulumi

config = pulumi.Config()
env = pulumi.get_stack()
org = config.require("org")

foundation = pulumi.StackReference(f"{org}/foundation/{env}")
vpc_id = foundation.require_output("vpc_id")
private_subnet_ids = foundation.require_output("private_subnet_ids")
kms_key_arn = foundation.require_output("kms_key_arn")
```

> [!IMPORTANT]
> `StackReference` requires read access to the upstream stack's state backend, not write access to its cloud resources. A workload CI pipeline can read `platform/prod` outputs while holding IAM permissions scoped strictly to its own application namespace and S3 bucket.

## Cross-Cloud Equivalence Reference

While resource schemas differ across AWS, GCP, and Azure, the architectural primitives map cleanly across all three providers:

| Capability | AWS | GCP | Azure |
| :--- | :--- | :--- | :--- |
| **Virtual Network** | `ec2.Vpc`, `ec2.Subnet`, `ec2.RouteTable` | `compute.Network`, `compute.Subnetwork` | `network.VirtualNetwork`, `network.Subnet` |
| **Egress / NAT** | `ec2.NatGateway` + `ec2.Eip` | `compute.Router` + `compute.RouterNat` | `network.NatGateway` + `network.PublicIPAddress` |
| **Encryption Keys (KMS)** | `kms.Key` + `kms.Alias` | `kms.KeyRing` + `kms.CryptoKey` | `keyvault.Vault` + `keyvault.Key` |
| **Kubernetes** | `eks.Cluster` (`pulumi-eks` / `aws`) | `container.Cluster` (GKE) | `containerservice.ManagedCluster` (AKS) |
| **Serverless Containers** | `ecs.Service` (Fargate) / `lambda.Function` | `cloudrunv2.Service` / `cloudfunctionsv2.Function` | `app.ContainerApp` / `web.WebApp` |
| **Object Storage** | `s3.BucketV2` | `storage.Bucket` | `storage.BlobContainer` on `storage.StorageAccount` |
| **Workload Identity** | IAM Role + OIDC (IRSA) or `eks.PodIdentityAssociation` | Service Account + `roles/iam.workloadIdentityUser` | `managedidentity.UserAssignedIdentity` + `FederatedIdentityCredential` |

## Explicit Multi-Region and Cross-Account Providers

Every Pulumi cloud package creates a **default provider** from stack configuration (`aws:region`, `gcp:project`, `azure-native:location`) or ambient environment variables. Relying on the default provider breaks as soon as a stack must:

- Provision a CloudFront TLS certificate in `us-east-1` while the application lives in `us-west-2`.
- Replicate S3 buckets or KMS keys across regions for disaster recovery.
- Write DNS records into a shared networking AWS account or GCP host project from a workload stack.

Instead, instantiate explicit `Provider` resources and pass them through `pulumi.ResourceOptions(provider=...)`:

```python
import pulumi
import pulumi_aws as aws

# Primary workload region
west_provider = aws.Provider(
    "aws-us-west-2",
    region="us-west-2",
)

# Secondary region for CloudFront ACM certificates or DR replicas
east_provider = aws.Provider(
    "aws-us-east-1",
    region="us-east-1",
)

# Cross-account provider assuming a DNS management role in the shared-services account
dns_account_provider = aws.Provider(
    "aws-shared-dns",
    region="us-east-1",
    assume_roles=[
        aws.ProviderAssumeRoleArgs(
            role_arn="arn:aws:iam::111122223333:role/Route53DelegationRole",
            session_name="pulumi-platform-dns",
        )
    ],
)

cdn_cert = aws.acm.Certificate(
    "cdn-cert",
    domain_name="app.example.com",
    validation_method="DNS",
    opts=pulumi.ResourceOptions(provider=east_provider),
)

validation_record = aws.route53.Record(
    "cdn-cert-validation",
    zone_id="Z0123456789ABCDEF",
    name=cdn_cert.domain_validation_options[0].resource_record_name,
    type=cdn_cert.domain_validation_options[0].resource_record_type,
    records=[cdn_cert.domain_validation_options[0].resource_record_value],
    ttl=60,
    opts=pulumi.ResourceOptions(provider=dns_account_provider),
)
```

For GCP and Azure, explicit providers follow the same pattern:

- **GCP:** `gcp.Provider("host-project", project="shared-vpc-prod", region="us-central1", impersonate_service_account="...")`
- **Azure:** `azure_native.Provider("hub-sub", subscription_id="00000000-...", tenant_id="11111111-...")`

> [!TIP]
> When passing a `ComponentResource` multiple providers across regions or clouds, pass `providers=[west_provider, east_provider]` or `providers={"aws": west_provider, "kubernetes": k8s_provider}` in `ResourceOptions`.

## Classic vs. Native Providers

Pulumi distributes two families of cloud providers:

1. **Classic (Terraform-bridged) providers (`pulumi-aws`, `pulumi-gcp`, `pulumi-azure`):** Built on top of Terraform provider schemas. They offer mature, ergonomic resource abstractions and battle-tested defaults, though newly launched cloud APIs may take weeks to appear.
2. **Native providers (`pulumi-aws-native`, `pulumi-azure-native`, `pulumi-google-native`):** Generated directly from the cloud vendor's own API specifications (AWS Cloud Control API, Azure Resource Manager OpenAPI specs, Google Discovery documents). They provide same-day coverage of new cloud services and exact 1:1 parity with vendor REST schemas.

### Practical Selection Rules

- **Azure:** Prefer `pulumi-azure-native` as your default. Classic `pulumi-azure` is largely legacy and lacks coverage for newer ARM API versions.
- **AWS:** Use `pulumi-aws` as your primary workhorse—it covers the broadest set of AWS services and helper arguments—and add `pulumi-aws-native` in the same stack when you need a brand-new Cloud Control resource or strict CloudFormation schema parity.
- **GCP:** Use `pulumi-gcp` as your primary provider for its stability and rich IAM/GKE helpers, supplementing with `pulumi-google-native` only when an API is not yet bridged.

Because Pulumi isolates providers by package name and URN type, classic and native resources coexist cleanly in the same stack and can reference each other's `Output` properties directly.

## Workload Identity Across Clouds

Static IAM access keys, JSON service account keys, and client secrets stored in Kubernetes Secrets create rotation overhead and blast-radius risk. Modern platform stacks bind Kubernetes ServiceAccounts (or CI runners) directly to cloud identities via OpenID Connect (OIDC) federation.

### AWS: IRSA and EKS Pod Identity

- **IRSA (IAM Roles for Service Accounts):** Associates an IAM OIDC identity provider with the EKS cluster's issuer URL. The IAM role trust policy checks `sub = "system:serviceaccount:<namespace>:<service-account>"`.
- **EKS Pod Identity (newer):** Eliminates per-cluster OIDC provider configuration by using a cluster-wide `eks.PodIdentityAssociation` resource that maps `(cluster_name, namespace, service_account)` directly to an IAM role ARN.

```python
pod_identity = aws.eks.PodIdentityAssociation(
    "orders-s3-identity",
    cluster_name=cluster.name,
    namespace="orders",
    service_account="orders-api",
    role_arn=orders_role.arn,
)
```

### GCP: Workload Identity Federation for GKE

GKE Workload Identity Federation maps a Kubernetes ServiceAccount (`<project>.svc.id.goog[<namespace>/<ksa>]`) to a Google Service Account (GSA) via `roles/iam.workloadIdentityUser`:

```python
ksa_member = pulumi.Output.concat(
    "serviceAccount:", project_id, ".svc.id.goog[orders/orders-api]"
)

wi_binding = gcp.serviceaccount.IAMMember(
    "orders-wi-binding",
    service_account_id=orders_gsa.name,
    role="roles/iam.workloadIdentityUser",
    member=ksa_member,
)
```

### Azure: Managed Identity + Federated Identity Credential

On AKS with OIDC issuer enabled, create a `UserAssignedIdentity` and attach a `FederatedIdentityCredential` matching the Kubernetes ServiceAccount subject:

```python
identity = azure_native.managedidentity.UserAssignedIdentity(
    "orders-identity",
    resource_group_name=rg.name,
    location=rg.location,
)

fed_cred = azure_native.managedidentity.FederatedIdentityCredential(
    "orders-fed-cred",
    resource_group_name=rg.name,
    resource_name_=identity.name,
    federated_identity_credential_resource_name="orders-api-ksa",
    issuer=aks_cluster.oidc_issuer_profile.issuer_url,
    subject="system:serviceaccount:orders:orders-api",
    audiences=["api://AzureADTokenExchange"],
)
```

## Runnable Multi-Layer Composition Pattern

The example below demonstrates a runnable local three-layer composition using `StackReference` contracts without requiring cloud credentials. Each layer is a separate Pulumi project; the Foundation layer exports network and KMS contract values, the Platform layer consumes them and exports cluster coordinates, and the Workload layer consumes the Platform contract.

### Layer 1: `foundation/__main__.py`

```python
import pulumi

env = pulumi.get_stack()

# Simulated Foundation contract outputs (in production, produced by aws.ec2.Vpc / aws.kms.Key)
vpc_id = f"vpc-{env}-0a1b2c3d"
private_subnet_ids = [f"subnet-{env}-1a", f"subnet-{env}-1b"]
kms_key_arn = f"arn:aws:kms:us-west-2:123456789012:key/foundation-{env}"

pulumi.export("vpc_id", vpc_id)
pulumi.export("private_subnet_ids", private_subnet_ids)
pulumi.export("kms_key_arn", kms_key_arn)
```

### Layer 2: `platform/__main__.py`

```python
import pulumi

config = pulumi.Config()
env = pulumi.get_stack()
org = config.require("org")

foundation = pulumi.StackReference(f"{org}/foundation/{env}")
vpc_id = foundation.require_output("vpc_id")
subnet_ids = foundation.require_output("private_subnet_ids")

cluster_name = pulumi.Output.concat("eks-", env, "-", vpc_id)
oidc_issuer = pulumi.Output.concat("https://oidc.eks.us-west-2.amazonaws.com/id/", env)

pulumi.export("cluster_name", cluster_name)
pulumi.export("oidc_issuer", oidc_issuer)
pulumi.export("subnet_count", subnet_ids.apply(len))
```

### Layer 3: `workloads/__main__.py`

```python
import pulumi

config = pulumi.Config()
env = pulumi.get_stack()
org = config.require("org")

platform = pulumi.StackReference(f"{org}/platform/{env}")
cluster_name = platform.require_output("cluster_name")
oidc_issuer = platform.require_output("oidc_issuer")

workload_summary = pulumi.Output.all(cluster_name, oidc_issuer).apply(
    lambda args: f"Deployed orders-api to {args[0]} using OIDC {args[1]}"
)

pulumi.export("deployment_summary", workload_summary)
```

Deploy the three layers in order with local state (`pulumi login --local`):

```bash
# 1. Deploy Foundation
(cd foundation && pulumi stack init dev && pulumi up --yes)

# 2. Deploy Platform (replace <org> with your local/cloud org, e.g. organization)
(cd platform && pulumi stack init dev && pulumi config set org organization && pulumi up --yes)

# 3. Deploy Workloads and verify resolved contract output
(cd workloads && pulumi stack init dev && pulumi config set org organization && pulumi up --yes)
(cd workloads && pulumi stack output deployment_summary)
```

Each layer maintains an independent state file, independent deployment cadence, and an explicit contract boundary enforced by `require_output`.
