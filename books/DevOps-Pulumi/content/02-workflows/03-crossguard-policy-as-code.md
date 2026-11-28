---
title: 'CrossGuard: Policy as Code in Python and OPA'
---

# CrossGuard: Policy as Code in Python and OPA

Unit tests with `pulumi.runtime.Mocks` ([Unit Testing Pulumi Programs with Mocks](../01-foundations/05-unit-testing-with-mocks.md)) verify the behavior of a single repository when its author remembers to run `pytest`. They cannot stop an engineer in another repository from opening port `22` to `0.0.0.0/0`, skipping encryption on a bucket, or deploying an unapproved instance family across fifty stacks. **Pulumi CrossGuard** closes that gap by running **Policy Packs** out-of-band inside the deployment engine during `pulumi preview` and `pulumi up`, enforcing organizational guardrails regardless of which language or stack authored the resources.

![CrossGuard Policy as Code flow showing a Pulumi program evaluated by the CrossGuard Policy Engine into advisory warnings, mandatory deployment blocks, or automatic remediations.](../../images/diagram-pulumi-crossguard.svg)

## Unit tests vs. CrossGuard policy packs

| Dimension | Unit tests (`pulumi.runtime.Mocks`) | CrossGuard (`pulumi-policy` / OPA) |
| :--- | :--- | :--- |
| **Scope** | Single Pulumi program | Every stack in an org or CI pipeline |
| **Authoring language** | Same language as the stack | Python, TypeScript, or OPA Rego (evaluates stacks written in *any* language) |
| **When it runs** | Before engine planning (`pytest`) | Inside `pulumi preview` and `pulumi up` via gRPC Policy Analyzer |
| **Enforcement modes** | Binary pass/fail | `advisory` (warn), `mandatory` (block), `remediate` (auto-fix), `disabled` |
| **Mutation capability** | Assertion-only | Can rewrite non-compliant inputs before cloud API calls via `remediate` |

> [!NOTE]
> CrossGuard runs as a separate gRPC **Policy Analyzer** plugin next to your program's language host. That means a Python or OPA policy pack can validate stacks written in TypeScript, Go, .NET, Java, or YAML without changing a single line of stack code.

## Enforcement levels and evaluation hooks

Every policy rule declares an **enforcement level** and targets one of two evaluation scopes:

1. **Enforcement levels (`EnforcementLevel`)**:
   - **`advisory`**: Prints a warning diagnostic during `preview` and `up` without failing the deployment. Ideal for rolling out new standards safely.
   - **`mandatory`**: Fails `pulumi preview` and aborts `pulumi up` with a non-zero exit code, turning CI checks into hard compliance gates.
   - **`remediate`**: Mutates non-compliant resource properties *before* the deployment engine creates or updates the resource (useful for automatically enabling bucket versioning or injecting required tags).
   - **`disabled`**: Keeps the rule registered in the pack while bypassing evaluation for a specific stack or policy group.
2. **Evaluation scopes**:
   - **`ResourceValidationPolicy`**: Runs per resource as each `RegisterResource` event arrives, giving fast feedback even before the full graph finishes.
   - **`StackValidationPolicy`**: Runs once after all resources in the stack have registered (`args.resources`), enabling cross-resource invariants such as verifying that every public subnet has a companion flow-log rule or capping total NAT gateways per stack.

## Writing a Python Policy Pack

A Python policy pack is a regular directory containing `PulumiPolicy.yaml`, `requirements.txt`, and `__main__.py`.

```yaml
# policy-pack/PulumiPolicy.yaml
runtime: python
description: Baseline security and naming guardrails
```

Inside `__main__.py`, define `ResourceValidationPolicy`, optional `remediate` callbacks, and `StackValidationPolicy` rules, then register them with `PolicyPack`:

```python
"""policy-pack/__main__.py — CrossGuard rules in Python."""
from typing import Any
import pulumi_policy as policy


def check_password_length(
    args: policy.ResourceValidationArgs,
    report_violation: policy.ReportViolation,
) -> None:
    if args.resource_type == "random:index/randomPassword:RandomPassword":
        min_len = int(args.get_config().get("minLength", 20))
        length = int(args.props.get("length", 0))
        if length < min_len:
            report_violation(
                f"RandomPassword '{args.name}' length ({length}) is below minimum {min_len}."
            )


def remediate_password_special_chars(
    args: policy.ResourceRemediationArgs,
) -> dict[str, Any] | None:
    """Force special=True on passwords when remediation is enabled."""
    if args.resource_type == "random:index/randomPassword:RandomPassword":
        if not args.props.get("special", True):
            updated = dict(args.props)
            updated["special"] = True
            return updated
    return None


def validate_s3_public_access(
    args: policy.ResourceValidationArgs,
    report_violation: policy.ReportViolation,
) -> None:
    if args.resource_type == "aws:s3/bucketPublicAccessBlock:BucketPublicAccessBlock":
        required_flags = (
            "blockPublicAcls",
            "blockPublicPolicy",
            "ignorePublicAcls",
            "restrictPublicBuckets",
        )
        missing = [flag for flag in required_flags if args.props.get(flag) is not True]
        if missing:
            report_violation(
                f"S3 BucketPublicAccessBlock must set {', '.join(missing)} to True."
            )


def require_stack_owner_tag(
    args: policy.StackValidationArgs,
    report_violation: policy.ReportViolation,
) -> None:
    """Stack-wide invariant: at least one resource must carry a 'service' keeper/tag."""
    has_owner = any(
        "owner" in (res.props.get("tags") or {}) or "owner" in (res.props.get("keepers") or {})
        for res in args.resources
    )
    if args.resources and not has_owner:
        report_violation(
            "Stack must declare at least one resource tagged or keyed with 'owner'."
        )


policy.PolicyPack(
    name="platform-guardrails",
    enforcement_level=policy.EnforcementLevel.MANDATORY,
    policies=[
        policy.ResourceValidationPolicy(
            name="password-minimum-length",
            description="Require strong generated passwords with configurable minimum length.",
            validate=check_password_length,
            config_schema=policy.PolicyConfigSchema(
                properties={
                    "minLength": {"type": "integer", "minimum": 12, "default": 20},
                }
            ),
        ),
        policy.ResourceValidationPolicy(
            name="password-require-special",
            description="Ensure RandomPassword enables special characters.",
            enforcement_level=policy.EnforcementLevel.REMEDIATE,
            remediate=remediate_password_special_chars,
        ),
        policy.ResourceValidationPolicy(
            name="s3-block-public-access",
            description="Prohibit S3 buckets from disabling public access blocks.",
            validate=validate_s3_public_access,
        ),
        policy.StackValidationPolicy(
            name="stack-owner-metadata",
            description="Require an owner tag or keeper somewhere in the stack.",
            enforcement_level=policy.EnforcementLevel.ADVISORY,
            validate=require_stack_owner_tag,
        ),
    ],
)
```

> [!IMPORTANT]
> **Notice property casing in CrossGuard**
>
> CrossGuard inspects the normalized provider wire schema (`camelCase` such as `blockPublicAcls` and `vpcSecurityGroupIds`), **not** Python's `snake_case` keyword argument names (`block_public_acls`). Always inspect `args.props` keys or check the provider's schema before writing production rules.

## Parameterizing policies per environment

One policy pack should cover `dev`, `staging`, and `prod` without duplicating code. Define `config_schema` on a policy and pass a JSON config file via `--policy-config`:

```json
{
  "password-minimum-length": {
    "enforcementLevel": "mandatory",
    "minLength": 24
  },
  "stack-owner-metadata": {
    "enforcementLevel": "mandatory"
  }
}
```

```bash
pulumi preview --policy-pack ./policy-pack --policy-config ./policy-prod.json
```

In Pulumi Cloud, administrators publish versioned policy packs once (`pulumi policy publish`) and attach them to **Policy Groups** (for example `production-stacks` vs `sandbox-stacks`), so every stack automatically runs the configured policies even when developers run `pulumi preview` locally.

## Policy as Code with OPA (Rego)

Teams that already standardize on Open Policy Agent (OPA) across Kubernetes admission controllers (Gatekeeper/Kyverno) and Terraform (`conftest`) can author CrossGuard packs in **Rego** instead of Python:

```yaml
# opa-pack/PulumiPolicy.yaml
runtime: opa
description: OPA Rego guardrails for Pulumi stacks
```

```rego
# opa-pack/security.rego
package pulumi

deny[msg] {
    input.type == "aws:ec2/securityGroup:SecurityGroup"
    ingress := input.props.ingress[_]
    ingress.cidrBlocks[_] == "0.0.0.0/0"
    ingress.fromPort <= 22
    ingress.toPort >= 22
    msg := sprintf("SecurityGroup %q exposes SSH (port 22) to 0.0.0.0/0", [input.name])
}

warn[msg] {
    input.type == "random:index/randomPassword:RandomPassword"
    input.props.length < 24
    msg := sprintf("RandomPassword %q should be at least 24 chars in production", [input.name])
}
```

In CrossGuard's OPA runtime, `deny[msg]` maps to `mandatory` enforcement and `warn[msg]` maps to `advisory` enforcement. You can unit-test the exact same `.rego` rules independently with `opa test ./opa-pack`.

## Integrating CrossGuard into CI gates

Run `--policy-pack` on every pull-request preview so policy violations appear alongside resource diffs before merge:

```bash
pulumi preview \
  --non-interactive \
  --diff \
  --policy-pack ./policy-pack \
  --policy-config ./policy-prod.json
```

When a `mandatory` policy calls `report_violation(...)`, `pulumi preview` exits non-zero even if the underlying cloud diff is valid, blocking the pull request until the author fixes the violation or requests an explicit exception.

## Hands-on lab: run and unit-test a local CrossGuard Policy Pack

In this lab you will create a local `pulumi_random` stack and a Python Policy Pack, watch `mandatory` rules block a weak password, watch `remediate` mutate properties in flight, and unit-test the policy function directly with `pytest`.

### Step 1: Initialize the local stack and policy pack directory

```bash
pulumi login --local
mkdir -p ~/pulumi-labs/09-crossguard/infra ~/pulumi-labs/09-crossguard/policy-pack
cd ~/pulumi-labs/09-crossguard/infra
pulumi new python --name cg-demo --description "CrossGuard lab" --stack dev --yes
./venv/bin/pip install pulumi-random
```

Create `~/pulumi-labs/09-crossguard/infra/__main__.py` with an intentionally weak password (`length=12`, `special=False`):

```python
import pulumi
import pulumi_random as random

pwd = random.RandomPassword(
    "db-password",
    length=12,
    special=False,
)

pulumi.export("password_len", pwd.length)
```

### Step 2: Create the Python Policy Pack

Create `~/pulumi-labs/09-crossguard/policy-pack/PulumiPolicy.yaml`:

```yaml
runtime: python
description: Local lab policy pack
```

Install `pulumi-policy` inside the policy pack's virtual environment and create `__main__.py`:

```bash
cd ~/pulumi-labs/09-crossguard/policy-pack
python3 -m venv venv && ./venv/bin/pip install "pulumi-policy>=1.12"
```

Save the following as `~/pulumi-labs/09-crossguard/policy-pack/__main__.py`:

```python
from typing import Any
import pulumi_policy as policy


def min_password_length(
    args: policy.ResourceValidationArgs,
    report_violation: policy.ReportViolation,
) -> None:
    if args.resource_type == "random:index/randomPassword:RandomPassword":
        length = int(args.props.get("length", 0))
        if length < 20:
            report_violation(f"Password '{args.name}' length {length} must be >= 20.")


def force_special_chars(args: policy.ResourceRemediationArgs) -> dict[str, Any] | None:
    if args.resource_type == "random:index/randomPassword:RandomPassword":
        if not args.props.get("special", True):
            props = dict(args.props)
            props["special"] = True
            return props
    return None


policy.PolicyPack(
    name="lab-policies",
    enforcement_level=policy.EnforcementLevel.MANDATORY,
    policies=[
        policy.ResourceValidationPolicy(
            name="min-password-length",
            description="Require passwords of at least 20 characters.",
            validate=min_password_length,
        ),
        policy.ResourceValidationPolicy(
            name="force-special-chars",
            description="Automatically enable special characters on RandomPassword.",
            enforcement_level=policy.EnforcementLevel.REMEDIATE,
            remediate=force_special_chars,
        ),
    ],
)
```

### Step 3: Preview with the policy pack and observe remediation + failure

```bash
cd ~/pulumi-labs/09-crossguard/infra
pulumi preview --policy-pack ../policy-pack
```

Expected behavior:
1. `force-special-chars` remediates `special` from `False` to `True` and prints a remediation notice.
2. `min-password-length` reports a `mandatory` violation (`Password 'db-password' length 12 must be >= 20.`) and exits non-zero.

Update `length=24` in `infra/__main__.py` and re-run `pulumi preview --policy-pack ../policy-pack` to confirm the preview passes cleanly.

### Step 4: Unit-test the policy logic directly with `pytest`

Policy functions are plain Python callables, so you can test edge cases in milliseconds without starting the engine:

```python
# policy-pack/test_policies.py
from types import SimpleNamespace
from __main__ import force_special_chars, min_password_length


def test_rejects_short_password():
    violations: list[str] = []
    args = SimpleNamespace(
        resource_type="random:index/randomPassword:RandomPassword",
        name="weak",
        props={"length": 12},
    )
    min_password_length(args, violations.append)
    assert len(violations) == 1
    assert "must be >= 20" in violations[0]


def test_remediates_special_flag():
    args = SimpleNamespace(
        resource_type="random:index/randomPassword:RandomPassword",
        props={"length": 24, "special": False},
    )
    patched = force_special_chars(args)
    assert patched is not None and patched["special"] is True
```

```bash
cd ~/pulumi-labs/09-crossguard/policy-pack
./venv/bin/pip install pytest && ./venv/bin/python -m pytest -q test_policies.py
```

### Step 5: Clean up

```bash
cd ~/pulumi-labs/09-crossguard/infra
pulumi stack rm dev --yes
```

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Checking `snake_case` keys in `args.props` | Policy silently never matches properties | Use `camelCase` schema property names (`blockPublicAcls`, `cidrBlocks`) |
| Enabling `remediate` without reviewing diffs | Auto-mutated properties cause unexpected diffs on next run | Prefer `mandatory` for explicit developer fixes; reserve `remediate` for safe defaults |
| Leaving new org rules `mandatory` on day one | Breaks unrelated teams mid-sprint | Roll out as `advisory` first, measure violations, then flip to `mandatory` |
| Forgetting to test policy packs themselves | Buggy `KeyError` crashes every CI preview in the org | Unit-test policy callbacks in `pytest` on every policy-pack PR |

## Summary

- **CrossGuard** evaluates organizational guardrails out-of-band during `pulumi preview` and `pulumi up` across stacks written in any Pulumi language.
- Choose `advisory` for gradual rollout, `mandatory` for CI gates, and `remediate` for automatic pre-create property patching.
- Write packs in Python (`pulumi-policy`) or OPA Rego (`runtime: opa`), parameterize thresholds with `--policy-config`, and unit-test policy functions directly.

## Sources

- [Pulumi CrossGuard (Policy as Code)](https://www.pulumi.com/docs/using-pulumi/crossguard/)
- [Authoring CrossGuard Policies](https://www.pulumi.com/docs/using-pulumi/crossguard/core-concepts/)
- [OPA Policy Packs](https://www.pulumi.com/docs/using-pulumi/crossguard/opa/)
- [Policy Remediation](https://www.pulumi.com/docs/using-pulumi/crossguard/remediation/)
