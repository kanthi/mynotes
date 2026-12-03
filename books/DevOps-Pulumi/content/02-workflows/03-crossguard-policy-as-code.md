---
title: 'CrossGuard: Policy as Code in Python and OPA'
---

# CrossGuard: Policy as Code in Python and OPA

![CrossGuard Policy as Code pipeline evaluating Pulumi resources and stacks against Python and OPA Rego rules into advisory, mandatory, or remediate outcomes.](../../images/diagram-pulumi-crossguard.svg)

Code reviews catch logic bugs, but reviewers easily miss a security group opened to `0.0.0.0/0` or an unencrypted storage bucket buried in a 400-line diff. **CrossGuard** is Pulumi's Policy as Code framework: it evaluates every resource and stack graph during `pulumi preview` and `pulumi up` before cloud APIs mutate production infrastructure.

CrossGuard policies run in two modes: **Python policy packs** (`pulumi_policy`), which can validate and automatically rewrite resource properties, and **Open Policy Agent (OPA)** Rego bundles compiled to WebAssembly (`.wasm`), which let security teams share one Rego rule library across Pulumi, Kubernetes admission controllers, and CI pipelines.

## Anatomy of a Python Policy Pack

A Python policy pack is a directory containing `PulumiPolicy.yaml`, `requirements.txt` (or `pyproject.toml`), and `__main__.py`.

```yaml
# PulumiPolicy.yaml
name: baseline-guardrails
runtime: python
```

Inside `__main__.py`, you instantiate `PolicyPack` with a list of `ResourceValidationPolicy` and `StackValidationPolicy` rules, each assigned an `EnforcementLevel`.

### Enforcement Levels

| Level | `EnforcementLevel` | Behavior during `preview` and `up` |
| :--- | :--- | :--- |
| **Advisory** | `EnforcementLevel.ADVISORY` | Prints a warning diagnostic; deployment continues |
| **Mandatory** | `EnforcementLevel.MANDATORY` | Blocks `pulumi up` (and fails `pulumi preview` in CI) |
| **Remediate** | `EnforcementLevel.REMEDIATE` | Runs a `remediate` hook to mutate properties before validation |
| **Disabled** | `EnforcementLevel.DISABLED` | Skips the policy without removing it from code |

### ResourceValidationPolicy

A `ResourceValidationPolicy` inspects one resource at a time. Its `validate` callback receives `args: ResourceValidationArgs` (containing `resource_type`, `name`, `urn`, `props`, and `opts`) and `report_violation: ReportViolation`.

```python
from pulumi_policy import (
    EnforcementLevel,
    PolicyPack,
    ReportViolation,
    ResourceValidationArgs,
    ResourceValidationPolicy,
)


def s3_no_public_read(
    args: ResourceValidationArgs, report_violation: ReportViolation
) -> None:
    if args.resource_type == "aws:s3/bucketAclV2:BucketAclV2":
        acl = args.props.get("acl")
        if acl in ("public-read", "public-read-write"):
            report_violation(
                f"Bucket ACL '{acl}' exposes objects publicly; use 'private'."
            )


no_public_s3 = ResourceValidationPolicy(
    name="s3-no-public-read",
    description="Prohibits public-read and public-read-write S3 ACLs.",
    enforcement_level=EnforcementLevel.MANDATORY,
    validate=s3_no_public_read,
)
```

### StackValidationPolicy

Some invariants span multiple resources—for example, ensuring a production stack defines at least one alert channel or that every VPC has an attached flow log. `StackValidationPolicy` runs once after all resource inputs in the graph are known:

```python
from pulumi_policy import (
    EnforcementLevel,
    PolicyPack,
    ReportViolation,
    StackValidationArgs,
    StackValidationPolicy,
)


def require_log_bucket(
    args: StackValidationArgs, report_violation: ReportViolation
) -> None:
    buckets = [
        r for r in args.resources if r.resource_type == "aws:s3/bucketV2:BucketV2"
    ]
    if buckets and not any("audit-logs" in r.name for r in buckets):
        report_violation("Stacks with S3 buckets must include an 'audit-logs' bucket.")


audit_bucket_policy = StackValidationPolicy(
    name="require-audit-log-bucket",
    description="Ensures stacks with S3 buckets include an audit-logs bucket.",
    enforcement_level=EnforcementLevel.ADVISORY,
    validate=require_log_bucket,
)
```

## Writing `remediate` Hooks Safely

With `EnforcementLevel.REMEDIATE`, a policy can attach a `remediate` callback that modifies `args.props` in place and returns the updated dictionary *before* the Pulumi engine sends inputs to the cloud provider.

```python
from typing import Any
from pulumi_policy import (
    EnforcementLevel,
    ResourceValidationArgs,
    ResourceValidationPolicy,
)


def enforce_default_tags(args: ResourceValidationArgs) -> dict[str, Any] | None:
    if args.resource_type != "aws:s3/bucketV2:BucketV2":
        return None
    props = dict(args.props)
    tags = dict(props.get("tags") or {})
    if tags.get("ManagedBy") == "pulumi":
        return None  # Already compliant; return None to avoid unnecessary mutations
    tags["ManagedBy"] = "pulumi"
    props["tags"] = tags
    return props


default_tags_policy = ResourceValidationPolicy(
    name="enforce-managed-by-tag",
    description="Injects ManagedBy=pulumi tag on S3 buckets.",
    enforcement_level=EnforcementLevel.REMEDIATE,
    remediate=enforce_default_tags,
)
```

> [!WARNING]
> Follow three safety rules when writing `remediate` hooks:
> 1. **Be idempotent**: If the resource already satisfies the rule, return `None`.
> 2. **Copy before mutating**: Clone `args.props` and nested dicts (`dict(...)`) rather than mutating shared references.
> 3. **Keep `validate` consistent**: If you pair `remediate` with `validate` on the same policy, remember that `remediate` runs *before* `validate`—so `validate` will see the remediated props, not the original ones.

During `pulumi preview`, CrossGuard only runs `remediate` if the policy pack is enabled with `REMEDIATE` enforcement; if the enforcement level is downgraded to `ADVISORY` or `MANDATORY`, the `remediate` hook is skipped and `validate` runs instead.

## OPA and Rego Policy Packs

Organizations that standardize on Open Policy Agent can compile Rego policies into WebAssembly (`.wasm`) bundles and evaluate them through CrossGuard without writing Python.

### Writing a Rego Policy

Pulumi passes the resource or stack payload under `input` (`input.type`, `input.name`, `input.properties`, `input.stack`). Deny rules return violation strings:

```rego
# policy.rego
package pulumi.compliance

deny[msg] {
    input.type == "aws:ec2/securityGroup:SecurityGroup"
    rule := input.properties.ingress[_]
    rule.cidrBlocks[_] == "0.0.0.0/0"
    rule.fromPort == 22
    msg := sprintf("SecurityGroup '%s' opens SSH (port 22) to 0.0.0.0/0", [input.name])
}
```

### Compiling to `.wasm` and Packaging

Compile the Rego package into a WebAssembly bundle using the `opa` CLI, then reference it in `PulumiPolicy.yaml`:

```bash
opa build -t wasm -e pulumi/compliance/deny policy.rego -o bundle.tar.gz
tar -xzf bundle.tar.gz /policy.wasm
```

```yaml
# PulumiPolicy.yaml for OPA
name: opa-network-guardrails
runtime: opa
```

You can test the compiled bundle locally against a Pulumi program using `pulumi preview --policy-pack ./opa-pack`.

## Organization Policy Groups in Pulumi Cloud

Passing `--policy-pack` on the command line is great for local development and CI, but individual developers could omit the flag locally. **Organization Policy Groups** in Pulumi Cloud enforce policy packs server-side across all stacks in an organization.

```bash
# Publish a versioned policy pack to Pulumi Cloud
pulumi policy publish my-org

# Enable a specific version on the default Policy Group with mandatory enforcement
pulumi policy enable my-org/baseline-guardrails 1.0.0 --policy-group default-policy-group
```

Once enabled on a Policy Group, Pulumi Cloud distributes the pack automatically whenever any team member runs `pulumi preview` or `pulumi up` against stacks in that group.

## Running `--policy-pack` in CI

Even when using self-managed backends (`file://`, `s3://`, `azblob://`), you can enforce CrossGuard in CI by checking out the policy pack repository and passing `--policy-pack` to `preview` and `up`:

```bash
pulumi preview \
  --stack prod \
  --policy-pack ./policies/baseline-guardrails \
  --policy-pack-config ./policies/prod-config.json \
  --non-interactive
```

Any `MANDATORY` violation causes `pulumi preview` and `pulumi up` to exit with a non-zero status code, failing the pull request check before merge.

## Unit-Testing Policies with `pytest`

Because `validate` and `remediate` callbacks are plain Python functions, you can unit-test them in milliseconds with `pytest`—no cloud account or Pulumi engine required.

```python
# test_policy.py
from pulumi_policy import ResourceValidationArgs, ResourceOptions
from policy_rules import s3_no_public_read, enforce_default_tags


def _make_args(resource_type: str, props: dict) -> ResourceValidationArgs:
    return ResourceValidationArgs(
        resource_type=resource_type,
        urn=f"urn:pulumi:dev::app::{resource_type}::test-res",
        name="test-res",
        props=props,
        opts=ResourceOptions(),
        stack_tags={},
    )


def test_s3_public_acl_triggers_violation() -> None:
    violations: list[str] = []
    args = _make_args("aws:s3/bucketAclV2:BucketAclV2", {"acl": "public-read"})
    s3_no_public_read(args, lambda msg, urn=None: violations.append(msg))
    assert len(violations) == 1
    assert "public-read" in violations[0]


def test_s3_private_acl_passes() -> None:
    violations: list[str] = []
    args = _make_args("aws:s3/bucketAclV2:BucketAclV2", {"acl": "private"})
    s3_no_public_read(args, lambda msg, urn=None: violations.append(msg))
    assert violations == []


def test_remediate_adds_managed_by_tag_idempotently() -> None:
    args = _make_args("aws:s3/bucketV2:BucketV2", {"tags": {"Env": "dev"}})
    updated = enforce_default_tags(args)
    assert updated is not None
    assert updated["tags"] == {"Env": "dev", "ManagedBy": "pulumi"}

    # Second pass should be a no-op
    args_second = _make_args("aws:s3/bucketV2:BucketV2", updated)
    assert enforce_default_tags(args_second) is None
```

## Runnable Local PolicyPack Lab

This self-contained lab creates a local Pulumi program with a `pulumi.ComponentResource` and a `PolicyPack` that validates and remediates it—running entirely on a local `file://` backend.

Create two directories side by side: `lab-app/` and `lab-policy/`.

### 1. Policy Pack (`lab-policy/`)

```yaml
# lab-policy/PulumiPolicy.yaml
name: local-lab-policy
runtime: python
```

```python
# lab-policy/__main__.py
from typing import Any
from pulumi_policy import (
    EnforcementLevel,
    PolicyPack,
    ReportViolation,
    ResourceValidationArgs,
    ResourceValidationPolicy,
)


def remediate_labels(args: ResourceValidationArgs) -> dict[str, Any] | None:
    if args.resource_type != "custom:app:Service":
        return None
    props = dict(args.props)
    if props.get("owner"):
        return None
    props["owner"] = "platform-default"
    return props


def require_https(
    args: ResourceValidationArgs, report_violation: ReportViolation
) -> None:
    if args.resource_type == "custom:app:Service":
        url = str(args.props.get("endpoint", ""))
        if not url.startswith("https://"):
            report_violation(f"Service '{args.name}' endpoint must use https://, got '{url}'.")


PolicyPack(
    name="local-lab-policy",
    policies=[
        ResourceValidationPolicy(
            name="default-owner",
            description="Sets default owner when omitted.",
            enforcement_level=EnforcementLevel.REMEDIATE,
            remediate=remediate_labels,
        ),
        ResourceValidationPolicy(
            name="require-https-endpoint",
            description="Requires https:// endpoints on custom services.",
            enforcement_level=EnforcementLevel.MANDATORY,
            validate=require_https,
        ),
    ],
)
```

### 2. Target Pulumi Program (`lab-app/`)

```yaml
# lab-app/Pulumi.yaml
name: policy-lab-app
runtime: python
```

```python
# lab-app/__main__.py
import pulumi


class LocalService(pulumi.ComponentResource):
    def __init__(self, name: str, endpoint: str, opts=None):
        super().__init__("custom:app:Service", name, {"endpoint": endpoint}, opts)
        self.register_outputs({"endpoint": endpoint})


LocalService("insecure-api", endpoint="http://api.internal")
```

### 3. Run and Observe the Violation

```bash
export PULUMI_BACKEND_URL="file:///tmp/pulumi-policy-lab"
export PULUMI_CONFIG_PASSPHRASE="lab"
mkdir -p /tmp/pulumi-policy-lab

cd lab-app
pulumi stack init dev
pulumi preview --policy-pack ../lab-policy
```

The preview fails with the mandatory violation `Service 'insecure-api' endpoint must use https://, got 'http://api.internal'.` Change `http://` to `https://` in `lab-app/__main__.py` and re-run `pulumi preview --policy-pack ../lab-policy` to see the pack pass.

## Related Chapters

- [Unit Testing with Mocks](../01-foundations/05-unit-testing-with-mocks.md)
- [Component Resources](../01-foundations/06-component-resources.md)
- [CI/CD Pipelines, OIDC, and Pulumi Deployments](05-cicd-and-pulumi-deployments.md)
