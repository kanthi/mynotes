---
title: What Pulumi is (and is not)
---

# What Pulumi is (and is not)

Pulumi is a declarative infrastructure-as-code platform that separates **how you express desired state** (a general-purpose program) from **how that state is reconciled** (a language-agnostic gRPC deployment engine). Instead of compiling a custom configuration language into JSON, Pulumi executes your Python program inside a language host, streams resource registrations to an engine over gRPC, diffs those registrations against the last known state snapshot, and drives provider plugins to converge reality toward the declared graph.

## Desired-state reconciliation vs imperative scripts

Imperative provisioning scripts—shell scripts calling `aws` CLI or Python scripts calling `boto3`—encode *actions*: "create a bucket, then attach a policy, then create a role." Running the same script twice usually fails with `BucketAlreadyExists` unless you hand-write idempotency checks, error handling, rollback paths, and dependency ordering for every resource type.

Desired-state reconciliation encodes *the target topology* rather than the transition steps:

1. **Declaration**: Your program declares the resources that should exist and the properties each resource should have.
2. **Observation**: The engine loads the prior state checkpoint (and optionally refreshes against live APIs).
3. **Planning (`preview`)**: The engine computes a minimal directed acyclic graph (DAG) of `same`, `create`, `update`, `replace`, or `delete` operations.
4. **Execution (`up`)**: The engine executes operations in topological order, parallelizing independent branches and recording every state transition atomically in the backend.

Crucially, **deleting a resource declaration from your Python code causes Pulumi to delete that resource from the environment**. In an imperative script, removing a `create_bucket()` call leaves the orphaned bucket behind indefinitely. In a desired-state engine, absence from the program's registered resource graph means the resource is no longer desired.

> [!IMPORTANT]
> Pulumi programs are still **declarative** even though they are written in an imperative language like Python. Your Python code does not call cloud APIs directly to create resources; it registers desired resource definitions with the engine, which decides whether to create, update, replace, or skip them.

## The two-way gRPC architecture

Pulumi's runtime is split into three cooperating processes communicating over local gRPC channels, backed by a state store.

![Pulumi execution architecture showing user program, language host, gRPC deployment engine, state backend, and resource provider plugins.](../../images/diagram-pulumi-architecture.svg)

### Language host (`pulumi-language-python`)

The Pulumi CLI spawns a language host for the project's runtime. The language host activates your `uv`/virtual environment, imports `pulumi`, and executes `__main__.py`.

When your code instantiates a resource (for example, `random.RandomPet("pet")`), the Python SDK does not talk to a cloud provider. Instead, it serializes the resource type, name, parent, and input properties into a `RegisterResourceRequest` and sends it over gRPC to the **ResourceMonitor** endpoint exposed by the deployment engine.

Because resource inputs often depend on outputs of other resources that have not yet been created, `RegisterResource` is asynchronous from the program's perspective: the SDK returns an `Output[T]` future immediately so the Python program can continue building the rest of the graph without blocking on network I/O.

### Deployment engine (`pulumi` CLI)

The deployment engine sits at the center and owns the **desired-state graph**, **checkpoint persistence**, and **step execution**:

- **ResourceMonitor server**: Receives `RegisterResource` and `Invoke` calls from the language host, resolves dependency edges, and schedules provider operations.
- **State backend**: Loads the previous stack checkpoint at startup and writes incremental checkpoint updates as each resource operation completes, preventing partial-failure amnesia.
- **Snapshot diffing**: Compares the newly registered resource inputs against the previous checkpoint's inputs and outputs.

### Resource provider plugins (`pulumi-resource-<provider>`)

Providers are standalone gRPC binaries (such as `pulumi-resource-random`, `pulumi-resource-aws`, or `pulumi-resource-kubernetes`) downloaded on demand and managed by the engine. Every provider implements a standard RPC contract:

| RPC Method | When Called | Responsibility |
| :--- | :--- | :--- |
| `Check` | Before `Diff` and `Create`/`Update` | Validates inputs, applies defaults, and reports configuration errors early. |
| `Diff` | When resource exists in prior state | Compares checked inputs with prior state; returns `DIFF_NONE`, `DIFF_SOME`, and lists properties requiring in-place update vs `replaces`. |
| `Create` | Resource is new or replaced | Calls the underlying API (or local logic) to provision the resource; returns physical `id` and computed `outputs`. |
| `Read` | During `pulumi refresh` or `pulumi import` | Queries the live system by physical `id` and returns current inputs and outputs for drift detection. |
| `Update` | `Diff` reports in-place changes | Mutates the existing resource without changing its physical `id`. |
| `Delete` | Resource removed from program or replaced | Tears down the resource by physical `id`. |

When a property marked as force-new changes, `Diff` populates `replaces`. The engine then executes either **create-before-delete** (default when possible, or forced via `delete_before_replace=False`) or **delete-before-create** (when unique naming constraints require tearing down the old resource first).

## URN identity and resource addressing

Every resource managed by Pulumi has two distinct identifiers:

1. **URN (Uniform Resource Name)**: Pulumi's logical address for the resource inside the state file.
2. **Physical ID**: The target system's identifier (for example, an AWS ARN, a Kubernetes `namespace/name`, or a random pet string).

A URN has a deterministic structure:

```text
urn:pulumi:<stack>::<project>::<qualified-type>::<logical-name>
```

For example, a `RandomPet` named `node-label` in stack `dev` of project `local-lab` has the URN:

```text
urn:pulumi:dev::local-lab::random:index/randomPet:RandomPet::node-label
```

When the resource is nested inside a `ComponentResource`, the parent type chain appears in the `<qualified-type>` segment:

```text
urn:pulumi:dev::local-lab::custom:infra:AppStack$random:index/randomPet:RandomPet::node-label
```

The engine uses the **URN**—not the physical ID—to match a resource in your Python program to an entry in the state checkpoint:

- If you rename the logical name in Python from `"node-label"` to `"worker-label"`, the URN changes. The engine sees a brand-new URN to create and an old URN to delete unless you supply an `aliases` option pointing to the prior URN.
- If you change a non-replacing property, the URN stays identical, `Diff` returns an in-place update, and the physical ID is preserved.

## Native vs bridged providers

Pulumi providers fall into two architectural categories:

| Characteristic | Bridged Providers | Native Providers |
| :--- | :--- | :--- |
| Upstream source | Wraps an existing Terraform provider via `pulumi-terraform-bridge` | Generated directly from cloud OpenAPI, CloudFormation, or Discovery specs |
| Examples | `pulumi-aws`, `pulumi-gcp`, `pulumi-cloudflare` | `pulumi-aws-native`, `pulumi-azure-native`, `pulumi-google-native`, `pulumi-kubernetes` |
| API coverage lag | Depends on upstream Terraform provider releases | Same-day or automated coverage from vendor specs |
| Schema & diff behavior | Inherits Terraform schema rules, state upgrade logic, and `CustomizeDiff` | Maps directly to cloud resource schemas and REST/JSON Patch semantics |

Both provider types implement the exact same gRPC `ResourceProvider` interface (`Check`, `Diff`, `Create`, `Read`, `Update`, `Delete`). Your Python program interacts with both identically, and a single stack can freely mix native and bridged providers—for instance, using `pulumi-aws` for higher-level VPC ergonomics alongside `pulumi-aws-native` for a newly launched AWS resource type.

## Why general-purpose languages change testing and abstraction

Embedding infrastructure declarations in Python changes the engineering workflow compared to static DSLs:

- **Real unit testing**: Because resource registration goes through `pulumi.runtime.set_mocks`, you can run `pytest` on your infrastructure code in milliseconds with zero network access, asserting that every storage resource has encryption enabled or every compute resource carries required cost-center tags.
- **Type checking and IDE tooling**: Static type checkers (`mypy`, `pyright`) catch mismatched types—such as passing an `int` where a `str` or `Input[bool]` is expected—before `pulumi preview` ever runs.
- **Standard abstraction mechanisms**: Loops, helper functions, dataclasses, `ComponentResource` classes, and standard Python packages replace copy-pasted modules and string-interpolated templates.
- **Single-language platform tooling**: The same Python codebase can define infrastructure, run policy checks, and drive deployments programmatically via the Automation API.

> [!WARNING]
> Having a full programming language does not mean you should perform arbitrary side effects inside a Pulumi program. Avoid mutating external databases, writing to local files, or calling cloud SDKs (`boto3`) directly inside `__main__.py`—those actions bypass `preview`, state tracking, and `destroy`.

## What Pulumi is not

Clarifying boundaries prevents misapplying Pulumi to problems better solved by adjacent tools:

- **Not a configuration management agent**: Pulumi provisions infrastructure resources (VMs, clusters, buckets, IAM roles, Kubernetes objects). It is not an SSH-based host configuration agent like Ansible, Chef, or Puppet for managing `/etc` files and systemd units inside a running OS—though it can bootstrap cloud-init/user-data or trigger immutable image builds.
- **Not a CI/CD runner**: The Pulumi CLI is a deployment engine, not a build server or pipeline scheduler. It integrates into GitHub Actions, GitLab CI, or Pulumi Deployments rather than replacing them.
- **Not magic zero-state provisioning**: Like Terraform, Pulumi relies on recorded state checkpoints to know what it previously created, which properties were inputs vs computed outputs, and what should be destroyed when removed from code. Losing or corrupting state without recovery requires importing existing resources back into the checkpoint.

## Local inspection lab: watching the engine without a cloud account

You can observe URN generation, `Check`/`Create`/`Diff` lifecycle behavior, and state checkpoints locally in under two minutes using `pulumi login --local` and `pulumi_random`.

### 1. Initialize a local project with `uv`

```bash
pulumi login --local
mkdir -p /tmp/pulumi-overview-lab && cd /tmp/pulumi-overview-lab
uv init --no-readme
uv add pulumi pulumi-random
```

Create `Pulumi.yaml` in `/tmp/pulumi-overview-lab`:

```yaml
name: overview-lab
runtime:
  name: python
  options:
    toolchain: uv
description: Local inspection lab for Pulumi engine mechanics
```

Create `__main__.py` with two linked resources—a random pet name and a random integer whose `keepers` map depends on the pet's `id` output:

```python
import pulumi
import pulumi_random as random

pet = random.RandomPet(
    "service-name",
    length=2,
    separator="-",
)

port = random.RandomInteger(
    "service-port",
    min=8000,
    max=9000,
    keepers={"service": pet.id},
)

pulumi.export("service_name", pet.id)
pulumi.export("service_port", port.result)
```

### 2. Preview, apply, and inspect the state checkpoint

Initialize a local stack and run `preview` followed by `up`:

```bash
pulumi stack init dev
pulumi preview
pulumi up --yes
```

Export the state checkpoint to JSON to inspect the exact URNs, physical IDs, parent-child links, and dependencies recorded by the engine:

```bash
pulumi stack export | python3 -m json.tool
```

Look for these fields in the exported checkpoint:

- `urn`: Notice `urn:pulumi:dev::overview-lab::pulumi:pulumi:Stack::overview-lab-dev` as the root stack resource, plus the two `random` URNs.
- `id`: The physical ID generated by `Create` (for example, `"calm-falcon"` for `RandomPet`).
- `propertyDependencies`: Under `service-port`, `keepers` lists the URN of `service-name`, proving the engine tracked the `pet.id` `Output` dependency edge.

### 3. Observe `Diff` and replacement

Change `length=2` to `length=3` in `__main__.py` and run `pulumi preview --diff`:

```bash
pulumi preview --diff
```

Because `length` is a force-new property on `RandomPet`, the provider's `Diff` RPC flags `length` as requiring replacement. Because `service-port` binds `keepers={"service": pet.id}`, the engine cascades the replacement to `service-port` as well.

Clean up the local stack and directory when finished:

```bash
pulumi destroy --yes
pulumi stack rm dev --yes
```

Next: [Getting started locally](../01-foundations/01-getting-started.md)
