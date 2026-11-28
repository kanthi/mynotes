---
title: 'Cloud Composition Patterns across AWS, GCP, and Azure'
---

# Cloud Composition Patterns across AWS, GCP, and Azure

Knowing individual resource classes (`aws.s3.Bucket`, `gcp.storage.Bucket`, `azure_native.storage.StorageAccount`) is only the starting line. Production cloud outages rarely happen because someone forgot a single API argument; they happen because networking, IAM, Kubernetes clusters, and stateless services were dumped into a single monolithic stack where an application change risks locking or replacing a shared VPC. Reliable platform engineering separates cloud infrastructure by **rate of change and blast radius**, standardizes **workload identity**, and encapsulates repeatable cloud topologies into typed `ComponentResource` layers.

![Three-layer cloud architecture separating Foundation networking and KMS, Platform cluster and identity, and Workload applications connected by StackReference.](../../images/diagram-pulumi-cloud-patterns.svg)

## The three-layer stack architecture

Split every production cloud footprint into three independent project layers wired together with `pulumi.StackReference`:

1. **Foundation layer (`core-network`)**: VPC/VNet, subnets, NAT gateways, private DNS zones, and KMS keys. Changes infrequently (monthly or quarterly) and sets `protect=True` on stateful roots.
2. **Platform layer (`platform-cluster`)**: EKS/GKE/AKS clusters, OIDC identity providers, ingress controllers, and shared observability agents. Reads `vpc_id` and `private_subnet_ids` from Foundation via `StackReference`.
3. **Workload layer (`billing-service`)**: Application deployments, service-specific IAM roles, RDS/Cloud SQL databases, and object buckets. Deploys independently multiple times per day without ever touching Foundation or Platform state.

| Architectural concern | Monolithic single stack | Layered stacks (`Foundation` -> `Platform` -> `Workload`) |
| :--- | :--- | :--- |
| **`pulumi preview` speed** | Slow (refreshes hundreds of unrelated resources) | Fast (seconds per service stack) |
| **Blast radius** | Typo in microservice config can alter shared networking | Network and cluster remain isolated behind read-only `StackReference` |
| **IAM least privilege** | Single CI role needs admin across network + cluster + apps | Each layer's CI role only holds permissions for its own resource types |
| **Team ownership** | Bottlenecked on one repo lock | Platform owns Foundation/Platform; product teams own Workloads |

## Cross-cloud mental model and provider selection

Pulumi supports both **Classic (Terraform-bridged)** and **Cloud-Native** providers across AWS, GCP, and Azure:

| Concept | AWS (`pulumi-aws` / `aws-native`) | GCP (`pulumi-gcp` / `google-native`) | Azure (`pulumi-azure-native`) |
| :--- | :--- | :--- | :--- |
| **Virtual network** | VPC + Subnets + Route Tables | VPC Network + Regional Subnets | VNet + Subnets + NSGs |
| **Managed Kubernetes** | Amazon EKS (`pulumi-eks`) | Google GKE (`gcp.container.Cluster`) | AKS (`azure_native.containerservice.ManagedCluster`) |
| **Pod / Workload Identity** | IRSA or EKS Pod Identity (`iam.Role`) | GKE Workload Identity (`serviceaccount.IAMMember`) | Azure Workload Identity (`ManagedIdentity`) |
| **Provider recommendation** | `pulumi-aws` + `pulumi-awsx` (mature defaults; use `aws-native` for day-0 APIs) | `pulumi-gcp` (most ergonomic; `google-native` for direct Cloud APIs) | `pulumi-azure-native` (100% ARM API coverage from day 0) |

> [!NOTE]
> **Using Crosswalk packages (`pulumi-awsx`, `pulumi-eks`) judiciously**
>
> High-level Crosswalk packages like `pulumi-awsx` (`awsx.ec2.Vpc`) and `pulumi-eks` (`eks.Cluster`) encode multi-resource best practices—automatically creating public/private subnets across Availability Zones, route tables, and OIDC providers in ~15 lines of Python. Use them to eliminate boilerplate, and drop down to raw `pulumi-aws` when you need custom transit-gateway or compliance topologies.

## Pattern 1: Environment-aware sizing with typed dataclasses

Never maintain separate `dev/` and `prod/` directories with copy-pasted code. Keep one parameterized `ComponentResource` and vary topology—such as single NAT gateway in `dev` versus high-availability per-AZ NAT gateways in `prod`—through typed configuration:

```python
"""network.py — Environment-parameterized AWS VPC blueprint."""
from dataclasses import dataclass
import ipaddress
import pulumi
import pulumi_aws as aws


@dataclass(frozen=True)
class NetworkConfig:
    cidr_block: str
    az_count: int
    ha_nat: bool  # True in prod (1 NAT per AZ), False in dev (1 shared NAT)

    def __post_init__(self) -> None:
        net = ipaddress.IPv4Network(self.cidr_block, strict=True)
        if net.prefixlen > 22:
            raise ValueError(f"VPC CIDR {self.cidr_block} must be /22 or larger")
        if self.az_count < 2:
            raise ValueError("az_count must be at least 2 for multi-AZ resilience")


class CoreNetwork(pulumi.ComponentResource):
    vpc_id: pulumi.Output[str]
    private_subnet_ids: pulumi.Output[list[str]]
    nat_gateway_ids: pulumi.Output[list[str]]

    def __init__(
        self,
        name: str,
        cfg: NetworkConfig,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("acme:cloud:CoreNetwork", name, None, opts)
        child_opts = pulumi.ResourceOptions(parent=self)

        base_net = ipaddress.IPv4Network(cfg.cidr_block, strict=True)
        subnets = list(base_net.subnets(new_prefix=base_net.prefixlen + 3))

        self.vpc = aws.ec2.Vpc(
            f"{name}-vpc",
            cidr_block=cfg.cidr_block,
            enable_dns_hostnames=True,
            enable_dns_support=True,
            tags={"Name": f"{name}-vpc"},
            opts=child_opts,
        )

        self.private_subnets: list[aws.ec2.Subnet] = []
        self.nat_gateways: list[aws.ec2.NatGateway] = []

        for idx in range(cfg.az_count):
            priv = aws.ec2.Subnet(
                f"{name}-priv-{idx}",
                vpc_id=self.vpc.id,
                cidr_block=str(subnets[idx]),
                tags={"Name": f"{name}-private-{idx}", "Tier": "private"},
                opts=child_opts,
            )
            self.private_subnets.append(priv)

        nat_count = cfg.az_count if cfg.ha_nat else 1
        for idx in range(nat_count):
            eip = aws.ec2.Eip(f"{name}-nat-eip-{idx}", domain="vpc", opts=child_opts)
            nat = aws.ec2.NatGateway(
                f"{name}-nat-{idx}",
                allocation_id=eip.id,
                subnet_id=self.private_subnets[idx].id,
                opts=child_opts,
            )
            self.nat_gateways.append(nat)

        self.vpc_id = self.vpc.id
        self.private_subnet_ids = pulumi.Output.all(*[s.id for s in self.private_subnets])
        self.nat_gateway_ids = pulumi.Output.all(*[n.id for n in self.nat_gateways])

        self.register_outputs({
            "vpc_id": self.vpc_id,
            "private_subnet_ids": self.private_subnet_ids,
            "nat_gateway_ids": self.nat_gateway_ids,
        })
```

## Pattern 2: Least-privilege workload identity (IRSA / Workload Identity)

Avoid attaching broad permissions to worker nodes. Instead, bind an IAM role (AWS IRSA) or Google Service Account directly to a Kubernetes `ServiceAccount` namespace and name, restricting access to the single bucket or secret prefix the workload owns:

```python
import json
import pulumi
import pulumi_aws as aws


class BucketWorkloadRole(pulumi.ComponentResource):
    role_arn: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        oidc_provider_arn: pulumi.Input[str],
        oidc_issuer_host: pulumi.Input[str],
        k8s_namespace: str,
        k8s_service_account: str,
        bucket_arn: pulumi.Input[str],
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("acme:cloud:BucketWorkloadRole", name, None, opts)
        child_opts = pulumi.ResourceOptions(parent=self)

        trust_policy = pulumi.Output.all(oidc_provider_arn, oidc_issuer_host).apply(
            lambda vals: json.dumps({
                "Version": "2012-10-17",
                "Statement": [{
                    "Effect": "Allow",
                    "Principal": {"Federated": vals[0]},
                    "Action": "sts:AssumeRoleWithWebIdentity",
                    "Condition": {
                        "StringEquals": {
                            f"{vals[1]}:sub": f"system:serviceaccount:{k8s_namespace}:{k8s_service_account}",
                            f"{vals[1]}:aud": "sts.amazonaws.com",
                        }
                    },
                }],
            })
        )

        self.role = aws.iam.Role(
            f"{name}-role",
            assume_role_policy=trust_policy,
            opts=child_opts,
        )

        access_policy = pulumi.Output.from_input(bucket_arn).apply(
            lambda arn: json.dumps({
                "Version": "2012-10-17",
                "Statement": [{
                    "Effect": "Allow",
                    "Action": ["s3:GetObject", "s3:PutObject", "s3:ListBucket"],
                    "Resource": [arn, f"{arn}/*"],
                }],
            })
        )

        self.policy = aws.iam.RolePolicy(
            f"{name}-s3-policy",
            role=self.role.id,
            policy=access_policy,
            opts=child_opts,
        )

        self.role_arn = self.role.arn
        self.register_outputs({"role_arn": self.role_arn})
```

## Pattern 3: Explicit `Provider` for multi-region and cross-account deploys

When a single stack deploys disaster-recovery replicas in a second region or assumes a role into a central security account, never mutate global environment variables. Instantiate explicit `Provider` objects and pass them via `ResourceOptions(providers=[...])` on components or `provider=...` on leaf resources:

```python
primary_aws = aws.Provider("primary", region="us-east-1")
dr_aws = aws.Provider("dr", region="us-west-2")

primary_net = CoreNetwork(
    "primary-net",
    NetworkConfig(cidr_block="10.10.0.0/16", az_count=3, ha_nat=True),
    opts=pulumi.ResourceOptions(providers=[primary_aws]),
)

dr_net = CoreNetwork(
    "dr-net",
    NetworkConfig(cidr_block="10.20.0.0/16", az_count=2, ha_nat=False),
    opts=pulumi.ResourceOptions(providers=[dr_aws]),
)
```

## Hands-on lab: test AWS network & IAM composition invariants offline

In this lab you will unit-test both `CoreNetwork` and `BucketWorkloadRole` above using `pulumi.runtime.Mocks` and `pytest` — verifying HA NAT scaling and least-privilege IAM policy JSON without an AWS account or credentials.

### Step 1: Set up the lab directory

```bash
mkdir -p ~/pulumi-labs/13-cloud-patterns && cd ~/pulumi-labs/13-cloud-patterns
python3 -m venv .venv && source .venv/bin/activate
pip install "pulumi>=3.100,<4" "pulumi-aws>=6.50" pytest
```

Save the `CoreNetwork` snippet above as `network.py` and the `BucketWorkloadRole` snippet as `iam_role.py`.

### Step 2: Create `test_cloud_patterns.py`

```python
import asyncio
import json
import pulumi
import pytest

asyncio.set_event_loop(asyncio.new_event_loop())


class CloudMocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        outputs = dict(args.inputs)
        if args.typ == "aws:iam/role:Role":
            outputs["arn"] = f"arn:aws:iam::123456789012:role/{args.name}"
        return [f"{args.name}-id", outputs]

    def call(self, args: pulumi.runtime.MockCallArgs):
        return {}


pulumi.runtime.set_mocks(CloudMocks(), preview=False)

from network import CoreNetwork, NetworkConfig  # noqa: E402
from iam_role import BucketWorkloadRole         # noqa: E402


@pulumi.runtime.test
def test_prod_creates_ha_nat_per_az_and_dev_creates_one():
    dev_net = CoreNetwork("dev", NetworkConfig("10.0.0.0/20", az_count=3, ha_nat=False))
    prod_net = CoreNetwork("prod", NetworkConfig("10.1.0.0/20", az_count=3, ha_nat=True))

    def check(vals):
        dev_nats, prod_nats = vals
        assert len(dev_nats) == 1
        assert len(prod_nats) == 3

    return pulumi.Output.all(dev_net.nat_gateway_ids, prod_net.nat_gateway_ids).apply(check)


@pulumi.runtime.test
def test_workload_role_avoids_wildcard_iam():
    workload = BucketWorkloadRole(
        "billing-s3",
        oidc_provider_arn="arn:aws:iam::123456789012:oidc-provider/eks.local",
        oidc_issuer_host="eks.local/id/ABC123",
        k8s_namespace="billing",
        k8s_service_account="billing-api",
        bucket_arn="arn:aws:s3:::acme-billing-prod",
    )

    def check(policy_json: str):
        doc = json.loads(policy_json)
        for stmt in doc["Statement"]:
            assert stmt["Action"] != "*"
            assert "*" not in stmt["Resource"]

    return workload.policy.policy.apply(check)


def test_cidr_validation_rejects_tiny_vpc():
    with pytest.raises(ValueError, match="/22 or larger"):
        NetworkConfig("10.0.0.0/28", az_count=2, ha_nat=False)
```

### Step 3: Execute the test suite

```bash
python -m pytest -q test_cloud_patterns.py
```

All three tests run in under a second and verify CIDR bounds, HA NAT allocation counts, and strict IAM policy scoping with zero cloud spend.

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Putting VPC, EKS, and app deployments in one stack | High blast radius and sluggish `preview` times | Split into Foundation, Platform, and Workload stacks with `StackReference` |
| Hardcoding `provider` config in global env vars for multi-region | Resources deploy into the wrong region silently | Instantiate explicit `aws.Provider` / `gcp.Provider` instances per region |
| Over-allocating NAT Gateways in `dev` (`ha_nat=True`) | Unnecessary monthly NAT + cross-AZ transfer costs | Parameterize `ha_nat=False` in non-prod via `NetworkConfig` |
| Granting `"Action": "*"` or `"Resource": "*"` in service IAM roles | Violates least privilege and fails security audits | Scope IRSA / Workload Identity roles to exact bucket ARNs and service accounts |

## Summary

- Layer cloud infrastructure by rate of change (**Foundation** -> **Platform** -> **Workload**) connected via `StackReference`.
- Use typed configuration dataclasses to parameterize HA topologies (`ha_nat`, `az_count`) across environments without duplicating code.
- Scope workload permissions using **OIDC / IRSA / Workload Identity** and pass explicit `Provider` instances for multi-region or cross-account deployments.

## Sources

- [Pulumi AWS Provider](https://www.pulumi.com/registry/packages/aws/)
- [Pulumi GCP Provider](https://www.pulumi.com/registry/packages/gcp/)
- [Pulumi Azure Native Provider](https://www.pulumi.com/registry/packages/azure-native/)
- [Organizing Projects and Stacks](https://www.pulumi.com/docs/iac/using-pulumi/organizing-projects-stacks/)
