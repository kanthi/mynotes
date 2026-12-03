---
title: Unit Testing Pulumi Programs with Mocks
---

# Unit Testing Pulumi Programs with Mocks

Cloud deployments take minutes and incur cost, which makes running `pulumi up` on every code edit impractical for fast feedback. Pulumi's mock runtime replaces the real gRPC engine and cloud providers with an in-memory implementation of `pulumi.runtime.Mocks`. Your Python program executes normally, registers resources and component hierarchies, and resolves `Output[T]` graphs in milliseconds inside `pytest`.

![In-memory Pulumi unit testing architecture where pytest drives a Pulumi program against a Mock Monitor implementing new_resource and call.](../../images/diagram-pulumi-mock-testing.svg)

## How `pulumi.runtime.Mocks` works

Normally, the Pulumi language host sends `RegisterResource` and `Invoke` RPCs to the engine's resource monitor, which delegates to provider plugins. When you call `pulumi.runtime.set_mocks(...)`, the SDK intercepts those calls in memory and routes them to two methods on your `Mocks` subclass:

| Method | Intercepts | Returns |
| :--- | :--- | :--- |
| `new_resource(args: MockResourceArgs)` | Every resource instantiation (`CustomResource` or `ComponentResource`) | `(id, outputs)` tuple: simulated provider ID and resolved output dictionary |
| `call(args: MockCallArgs)` | Every provider data-source lookup (`aws.get_caller_identity`, `get_ami`, etc.) | Output dictionary representing the data-source response |

`MockResourceArgs` exposes:
- `args.typ`: Resource type token (for example, `"aws:s3/bucket:Bucket"` or `"custom:network:Vpc"`).
- `args.name`: Logical resource name passed to the constructor.
- `args.inputs`: Dictionary of resolved input properties after `Output` dependencies settle.
- `args.provider`: Optional provider reference string.
- `args.stack` and `args.project`: Current stack and project names.

`MockCallArgs` exposes `args.token`, `args.inputs`, `args.provider`, `args.stack`, and `args.project`.

```python
from typing import Any
import pulumi


class InfraMocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str | None, dict[str, Any]]:
        outputs = dict(args.inputs)
        if args.typ == "aws:s3/bucket:Bucket":
            outputs.setdefault("arn", f"arn:aws:s3:::{args.name}-mock")
            outputs.setdefault("bucket", f"{args.name}-mock")
        elif args.typ == "aws:ec2/vpc:Vpc":
            outputs.setdefault("arn", f"arn:aws:ec2:us-west-2:123456789012:vpc/{args.name}-id")
        return (f"{args.name}-id", outputs)

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        if args.token == "aws:index/getCallerIdentity:getCallerIdentity":
            return {"accountId": "123456789012", "arn": "arn:aws:iam::123456789012:root"}
        return {}
```

Notice that `new_resource` starts by copying `args.inputs` into `outputs`. Real providers echo input properties back as output attributes alongside server-computed fields (`id`, `arn`, `endpoint`); mirroring `args.inputs` ensures downstream resources reading `bucket.bucket` or `vpc.cidr_block` receive expected values.

## `set_mocks(..., preview=False)` and `@pulumi.runtime.test`

Register your mocks before importing or constructing resources:

```python
pulumi.runtime.set_mocks(
    InfraMocks(),
    project="payments-platform",
    stack="test",
    preview=False,
)
```

Setting `preview=False` is critical for unit tests. When `preview=True`, the mock runtime leaves computed resource outputs unknown, causing `.apply()` assertions to be skipped. With `preview=False`, every mocked resource resolves immediately to the `(id, outputs)` returned by `new_resource`, so all `.apply()` callbacks and `Output.all()` assertions execute deterministically.

Because `Output` resolution is asynchronous, `pytest` functions that inspect resource outputs must be decorated with `@pulumi.runtime.test`. This decorator runs the test inside Pulumi's async event loop and waits for every `Output` returned by the test function (or registered during the test) to settle before `pytest` marks the test as passed.

```python
import pulumi


@pulumi.runtime.test
def test_bucket_naming() -> pulumi.Output[None]:
    bucket = create_logs_bucket("audit")

    def check(args: list[str]) -> None:
        bucket_id, bucket_arn = args
        assert bucket_id == "audit-id"
        assert bucket_arn.startswith("arn:aws:s3:::audit")

    return pulumi.Output.all(bucket.id, bucket.arn).apply(check)
```

> [!IMPORTANT]
> Always **return** the `Output` chain from `@pulumi.runtime.test` functions. If you write `pulumi.Output.all(...).apply(check)` without `return`, the test can exit before the `apply` callback runs, causing silent false-positive passes when an assertion would have failed.

## Testing `ComponentResource` hierarchies

A `ComponentResource` groups child resources under a common parent. To verify that a component constructs the right children and exports the expected outputs, you can either:

1. Inspect the component's public attributes (`vpc.vpc_id`, `vpc.subnet_ids`) directly via `Output.all(...).apply(...)`.
2. Record every `MockResourceArgs` inside `InfraMocks` (for example, in a `self.created_resources` list) so tests can assert across the entire graph—including internal child resources that the component does not expose as attributes.

Recording resources in the mock monitor is especially useful for compliance checks:

```python
class RecordingMocks(pulumi.runtime.Mocks):
    def __init__(self) -> None:
        self.resources: list[pulumi.runtime.MockResourceArgs] = []

    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str | None, dict[str, Any]]:
        self.resources.append(args)
        return (f"{args.name}-id", dict(args.inputs))

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        return {}
```

## Verifying security and governance invariants

Mock tests excel at catching misconfigurations before any cloud API is called. Four high-value invariants to enforce in unit tests:

- **No public S3 buckets**: Assert that every `BucketPublicAccessBlock` (or bucket ACL) sets `block_public_acls=True`, `block_public_policy=True`, `ignore_public_acls=True`, and `restrict_public_buckets=True`.
- **Mandatory tags**: Assert that every taggable resource carries required keys such as `env`, `owner`, and `cost-center`.
- **KMS encryption at rest**: Assert that storage buckets, databases, and queues specify KMS encryption rather than unencrypted defaults.
- **CIDR bounds**: Assert that VPC and subnet CIDRs use valid RFC 1918 private ranges and never overlap.

## Mock limitations vs ephemeral integration tests

Mocks test **your Python logic**, not cloud provider behavior. Understanding the boundary prevents over-reliance on unit tests:

| What mocks verify | What mocks cannot verify |
| :--- | :--- |
| Resource counts, names, and conditional branching | Cloud API quotas, IAM permission errors, and invalid region SKUs |
| Tagging, CIDR math, and encryption flags | Provider schema validation errors or immutable field replacement rules |
| `Output.all()` / `Output.concat()` / JSON policy formatting | Real network reachability, DNS propagation, or Helm chart rendering |
| `ComponentResource` wiring and exported outputs | Circular dependencies caused by live cloud side-effects |

Pair fast mock unit tests (run on every commit in seconds) with **ephemeral integration tests** using the Automation API or `pulumi up` against a short-lived sandbox stack for critical modules before merging to `main`.

## Complete runnable `pytest` suite

The following self-contained example requires only `pulumi` and `pytest`—no cloud provider plugins—because it models resources using `pulumi.CustomResource` and `pulumi.ComponentResource`.

Create a project directory and install dependencies:

```bash
mkdir pulumi-mock-lab && cd pulumi-mock-lab
python3 -m venv venv && source venv/bin/activate
pip install pulumi pytest
```

Create `infra.py`:

```python
import ipaddress
from typing import Any
import pulumi


class Vpc(pulumi.CustomResource):
    cidr_block: pulumi.Output[str]
    tags: pulumi.Output[dict[str, str]]

    def __init__(
        self,
        name: str,
        cidr_block: pulumi.Input[str],
        tags: pulumi.Input[dict[str, str]],
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__(
            "custom:network:Vpc",
            name,
            {"cidr_block": cidr_block, "tags": tags},
            opts,
        )


class Bucket(pulumi.CustomResource):
    acl: pulumi.Output[str]
    kms_key_id: pulumi.Output[str]
    tags: pulumi.Output[dict[str, str]]

    def __init__(
        self,
        name: str,
        acl: pulumi.Input[str],
        kms_key_id: pulumi.Input[str],
        tags: pulumi.Input[dict[str, str]],
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__(
            "custom:storage:Bucket",
            name,
            {"acl": acl, "kms_key_id": kms_key_id, "tags": tags},
            opts,
        )


class SecureWorkload(pulumi.ComponentResource):
    vpc: Vpc
    bucket: Bucket
    summary: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        cidr_block: str,
        env: str,
        kms_key_id: str,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("custom:platform:SecureWorkload", name, None, opts)

        network = ipaddress.ip_network(cidr_block, strict=True)
        if not network.is_private:
            raise ValueError(f"CIDR {cidr_block} must be RFC 1918 private")

        base_tags = {"env": env, "owner": "platform-eng", "managed-by": "pulumi"}
        child_opts = pulumi.ResourceOptions(parent=self)

        self.vpc = Vpc(f"{name}-vpc", cidr_block=cidr_block, tags=base_tags, opts=child_opts)
        self.bucket = Bucket(
            f"{name}-artifacts",
            acl="private",
            kms_key_id=kms_key_id,
            tags=base_tags,
            opts=child_opts,
        )
        self.summary = pulumi.Output.all(self.vpc.id, self.bucket.id).apply(
            lambda ids: f"vpc={ids[0]} bucket={ids[1]}"
        )
        self.register_outputs({"summary": self.summary})
```

Create `test_infra.py`:

```python
import ipaddress
from typing import Any
import pulumi
import pytest

from infra import SecureWorkload


class LabMocks(pulumi.runtime.Mocks):
    def __init__(self) -> None:
        self.created: list[pulumi.runtime.MockResourceArgs] = []

    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str | None, dict[str, Any]]:
        self.created.append(args)
        return (f"{args.name}-id", dict(args.inputs))

    def call(self, args: pulumi.runtime.MockCallArgs) -> dict[str, Any]:
        return {}


@pytest.fixture
def mocks() -> LabMocks:
    mock_impl = LabMocks()
    pulumi.runtime.set_mocks(mock_impl, project="lab", stack="unit", preview=False)
    return mock_impl


@pulumi.runtime.test
def test_secure_workload_invariants(mocks: LabMocks) -> pulumi.Output[None]:
    workload = SecureWorkload(
        "payments",
        cidr_block="10.42.0.0/16",
        env="prod",
        kms_key_id="arn:aws:kms:us-west-2:123456789012:key/abc-123",
    )

    def verify(args: tuple[str, dict[str, str], str, str, dict[str, str], str]) -> None:
        cidr, vpc_tags, acl, kms_key, bucket_tags, summary = args

        # 1. CIDR bounds check
        net = ipaddress.ip_network(cidr, strict=True)
        assert net.is_private
        assert net.prefixlen <= 24

        # 2. Mandatory tags on all resources
        for tag_set in (vpc_tags, bucket_tags):
            assert {"env", "owner", "managed-by"}.issubset(tag_set.keys())
            assert tag_set["env"] == "prod"

        # 3. No public buckets + KMS encryption required
        assert acl == "private"
        assert kms_key.startswith("arn:aws:kms:")

        # 4. Component output wiring
        assert summary == "vpc=payments-vpc-id bucket=payments-artifacts-id"

        # 5. Component hierarchy recorded by mock monitor
        types = [r.typ for r in mocks.created]
        assert "custom:platform:SecureWorkload" in types
        assert "custom:network:Vpc" in types
        assert "custom:storage:Bucket" in types

    return pulumi.Output.all(
        workload.vpc.cidr_block,
        workload.vpc.tags,
        workload.bucket.acl,
        workload.bucket.kms_key_id,
        workload.bucket.tags,
        workload.summary,
    ).apply(verify)


def test_rejects_public_cidr(mocks: LabMocks) -> None:
    with pytest.raises(ValueError, match="RFC 1918 private"):
        SecureWorkload(
            "bad-net",
            cidr_block="8.8.8.0/24",
            env="dev",
            kms_key_id="arn:aws:kms:us-west-2:123456789012:key/abc-123",
        )
```

Run the suite:

```bash
pytest -v
```

Both tests execute completely in memory with zero network calls and verify the component hierarchy, output resolution, and security invariants in under a second.
