---
title: Inputs, Outputs and the Dependency Graph
---

# Inputs, Outputs and the Dependency Graph

A Pulumi program does not create cloud resources imperatively as Python lines execute. Instead, executing `__main__.py` registers desired resource states with the Pulumi engine and wires their asynchronous results together into a directed acyclic graph (DAG). The types that carry values across that graph—`Input[T]` and `Output[T]`—track not just data, but also whether a value is known yet, whether it is secret, and which resource URNs produced it.

![Pulumi Output dependency DAG showing parallel root resources feeding dependent resources and Output.all combining values into a secret export.](../../images/diagram-pulumi-outputs-dag.svg)

## `Input[T]` vs `Output[T]`

When you instantiate a resource in Python, its constructor arguments accept `pulumi.Input[T]`, while the attributes exposed on the returned resource instance are `pulumi.Output[T]`.

In `pulumi`, `Input[T]` is a type union:

```python
Input[T] = Union[T, Awaitable[T], Output[T]]
```

This union lets you pass a plain literal (`"us-west-2"`), a Python coroutine or `asyncio.Future`, or an `Output[str]` from an upstream resource into the same resource argument.

An `Output[T]` is fundamentally different from a plain value or even a standard `Awaitable[T]`. Every `Output[T]` encapsulates four pieces of state inside the Pulumi runtime:

| Field | Purpose | Example |
| :--- | :--- | :--- |
| **Value (`future`)** | The resolved `T` once the engine finishes the operation | `"10.0.1.0/24"` or `"arn:aws:s3:::logs"` |
| **Knownness (`is_known`)** | Whether the value is available during the current phase | `False` during `preview` for computed IDs; `True` during `up` |
| **Secretness (`is_secret`)** | Whether the value is tainted as sensitive | `True` if derived from `config.require_secret(...)` or a secret resource field |
| **Dependencies (`resources`)** | Set of resource URNs that produced or contributed to this output | `{urn:pulumi:dev::app::aws:ec2/vpc:Vpc::main}` |

Because `Output[T]` carries dependency URNs alongside the value, passing `vpc.id` into `Subnet(..., vpc_id=vpc.id)` automatically adds an edge from `vpc` to `subnet` in the resource graph. The engine schedules `vpc` first, waits for its `id` output to resolve, and only then invokes `Create` for `subnet`. Root resources with no shared `Output` edges run in parallel.

> [!NOTE]
> A Python f-string cannot unwrap a Pulumi output, and ordinary JSON encoding can raise a serialization error. Use `pulumi.Output.concat` or `pulumi.Output.json_dumps` to preserve the dependency information.

## When does an apply callback run?

Calling `.apply(func)` registers a transformation and returns an output. The important distinction during preview is whether the input value is known. With the default Python behavior, a known input can run the callback during preview. An unknown input defers the transformation and leaves the result unknown in that preview.

| Expression | What to expect in a preview |
| --- | --- |
| `pulumi.Output.from_input("dev").apply(str.upper)` | The input is already available, so the result can be `DEV`. |
| `vpc.id.apply(str.upper)` for a new provider-assigned ID | The callback cannot compute the transformed ID until the ID is known. |
| `pulumi.Output.all("dev", vpc.id).apply(lambda pair: "-".join(pair))` | One unknown member keeps the combined result unknown. |

The downstream expression still carries dependencies. Keep resource registration outside the transformation so the preview can show the intended graph. See [Pulumi’s apply guide](https://www.pulumi.com/docs/iac/concepts/inputs-outputs/apply/).

```python
import pulumi

# Suppose vpc.id is unknown during `pulumi preview` because the VPC does not exist yet.
# During `preview`, the lambda never runs, and `formatted_tag` stays unknown.
# During `up`, once the VPC is created, the lambda runs with the real ID string.
formatted_tag = vpc.id.apply(lambda vid: f"vpc-owner-{vid}")
```

This design prevents `TypeError` and `AttributeError` crashes during `preview` when callbacks expect concrete strings, lists, or dictionaries. It also means you cannot rely on `.apply()` running during `preview` to validate inputs or compute resource counts.

> [!WARNING]
> Never create Pulumi resources inside `.apply()`. Because `.apply()` is skipped when inputs are unknown, any resource instantiated inside `.apply()` will be invisible during `pulumi preview` and omitted from the preview diff. Resources can also be registered too late or with broken parent/dependency tracking. Always construct resources at the top level of the program or inside a `ComponentResource`, passing `Output[T]` values into their arguments.

## Combining and transforming Outputs

Pulumi provides built-in helpers so you rarely need raw `.apply()` calls for string formatting, multi-output joins, or JSON serialization.

### `Output.all()` with lists, dicts, and keyword arguments

`Output.all()` waits for multiple `Input[T]` values to resolve, merges their dependency URNs, and taints the combined result as secret if **any** input is secret.

It supports three calling styles:

```python
import pulumi

# 1. Positional arguments -> callback receives a list (or tuple) of resolved values
endpoint_url = pulumi.Output.all(db.address, db.port, db.name).apply(
    lambda args: f"postgres://{args[0]}:{args[1]}/{args[2]}"
)

# 2. Keyword arguments -> callback receives a dict keyed by the argument names
conn_info = pulumi.Output.all(host=db.address, port=db.port, name=db.name).apply(
    lambda kwargs: f"host={kwargs['host']} port={kwargs['port']} dbname={kwargs['name']}"
)

# 3. Single dict or list passed to Output.all() -> resolves to Output[dict] or Output[list]
resolved_list = pulumi.Output.all([subnet_a.id, subnet_b.id])
resolved_map = pulumi.Output.all({"primary": subnet_a.id, "secondary": subnet_b.id})
```

The keyword-argument form (`Output.all(host=..., port=...)`) is preferred over positional indexing because it avoids off-by-one bugs when adding or reordering inputs.

### `Output.concat()` and `Output.format()`

For string interpolation, `Output.concat()` and `Output.format()` replace verbose `.apply()` lambdas while preserving unknownness, secretness, and dependency tracking:

```python
import pulumi

# Output.concat concatenates any mix of plain strings and Output[str]
bucket_arn = pulumi.Output.concat("arn:aws:s3:::", bucket.id, "/*")

# Output.format supports standard Python format strings
dsn = pulumi.Output.format(
    "postgres://{0}:{1}@{2}:5432/{3}",
    db_user,
    db_password,   # if db_password is secret, `dsn` is automatically marked secret
    db.endpoint,
    db_name,
)
```

### `Output.json_dumps()` and `Output.json_loads()`

IAM policies, Kubernetes manifests, and webhook payloads often mix static structure with dynamic resource ARNs. `Output.json_dumps()` recursively traverses nested dicts and lists, waits for all embedded `Output[T]` leaves to resolve, and serializes the result to JSON. `Output.json_loads()` performs the inverse, parsing a JSON `Output[str]` into an `Output[Any]`.

```python
import pulumi

policy_json = pulumi.Output.json_dumps({
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Action": ["s3:GetObject"],
            "Resource": [pulumi.Output.concat(bucket.arn, "/*")],
        }
    ],
})

parsed_statement_count = policy_json.apply(lambda s: s)  # or Output.json_loads(policy_json)
decoded_policy = pulumi.Output.json_loads(policy_json)
first_effect = decoded_policy.apply(lambda doc: doc["Statement"][0]["Effect"])
```

If any nested `Output` inside `Output.json_dumps()` is secret, the resulting JSON string `Output[str]` is marked secret in state and CLI output.

### Lifting attributes and indexing

`Output[T]` supports attribute access and subscripting directly on the `Output` wrapper when `T` is a dict, list, or typed output object:

```python
first_subnet_id = vpc.subnet_ids[0]        # equivalent to vpc.subnet_ids.apply(lambda ids: ids[0])
primary_cidr = vpc_info["primary_cidr"]    # equivalent to vpc_info.apply(lambda info: info["primary_cidr"])
```

Lifting works cleanly for single-key lookups, while `.apply()` or `Output.all()` remains clearer for multi-step transformations.

## Explicit graph and lifecycle controls in `ResourceOptions`

Implicit data-flow edges created by passing `Output[T]` values cover most dependencies. When two resources interact out-of-band—or when you need to control diffing and replacement behavior—use `pulumi.ResourceOptions`.

### `depends_on`

`depends_on` adds explicit ordering edges without passing any data between resources. Common cases include waiting for an IAM role policy attachment to propagate before launching a compute workload, or ensuring an ingress controller exists before creating a `Certificate` resource.

```python
import pulumi

worker = ComputeInstance(
    "worker",
    role_name=role.name,
    opts=pulumi.ResourceOptions(depends_on=[role_policy_attachment]),
)
```

`depends_on` accepts a list of `Resource` instances (or an `Output[Sequence[Resource]]`). Passing a `ComponentResource` in `depends_on` makes the dependent resource wait for **all** child resources registered under that component.

### `ignore_changes`

`ignore_changes` tells Pulumi to disregard diffs on specific resource properties after initial creation. Use it when an external controller, autoscaler, or human operator mutates a field out-of-band (for example, `replicas` managed by a Kubernetes HPA, or `tags` added by a cloud governance bot):

```python
deployment = Deployment(
    "api",
    replicas=3,
    image="ghcr.io/example/api:v1.4.2",
    opts=pulumi.ResourceOptions(ignore_changes=["replicas"]),
)
```

During initial `Create`, `replicas=3` is still sent. On subsequent `preview` and `up` runs, Pulumi excludes `replicas` from the diff even if the live cluster scaled to `8`.

### `replace_on_changes`

`replace_on_changes` forces a full replace (create-before-delete or delete-before-create) whenever any listed property changes, even if the provider schema normally permits an in-place update:

```python
bootstrap_config = ConfigMap(
    "bootstrap-config",
    data={"version": "2"},
    opts=pulumi.ResourceOptions(replace_on_changes=["data"]),
)
```

You can pass `["*"]` to force replacement on any property change, or target nested paths such as `["spec.template"]`.

## Avoiding side-effects inside `.apply()`

Because `.apply()` runs asynchronously inside the event loop—and only when inputs are known—side-effects inside `.apply()` introduce subtle bugs:

- **Preview-dependent execution**. A callback may run during preview when its inputs are known and be skipped when they are unknown. Either outcome makes it a poor place for a file write or an HTTP request.
- **Unordered execution**: Parallel branches of the DAG resolve in nondeterministic order. Mutating shared Python state inside `.apply()` causes race conditions.
- **No rollback or state tracking**: External API calls made inside `.apply()` are invisible to `pulumi destroy` and `pulumi refresh`.

If you genuinely need imperative side-effects tied to resource lifecycle (create, update, delete), model them as a `pulumi.dynamic.Resource` or use a provider resource such as `command.local.Command`. Keep `.apply()` functions pure: input values in, transformed value out.

> [!TIP]
> Treat `.apply()` callbacks like pure SQL expressions or map functions. If a callback performs I/O or mutates state outside its return value, move that work into a resource provider or post-deployment Automation API script.

## Runnable local DAG lab

This self-contained lab uses `pulumi.dynamic.Resource`—no cloud account or external provider binary required—to demonstrate parallel root nodes, implicit `Output` edges, `depends_on`, `Output.all()`, `Output.concat()`, `Output.json_dumps()`, and secret taint propagation.

Create a new directory and initialize a local Pulumi project:

```bash
mkdir pulumi-dag-lab && cd pulumi-dag-lab
pulumi login --local
python3 -m venv venv && source venv/bin/activate
pip install pulumi
```

Create `Pulumi.yaml`:

```yaml
name: pulumi-dag-lab
runtime:
  name: python
  options:
    virtualenv: venv
description: Local Output DAG and ResourceOptions lab
```

Create `__main__.py`:

```python
import hashlib
import json
from typing import Any
import pulumi
from pulumi.dynamic import CreateResult, Resource, ResourceProvider


class LocalNodeProvider(ResourceProvider):
    """In-memory dynamic provider simulating resource creation and computed IDs."""

    def create(self, props: dict[str, Any]) -> CreateResult:
        name = props["name"]
        payload = json.dumps(props, sort_keys=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()[:12]
        return CreateResult(
            id_=f"{name}-{digest}",
            outs={
                "name": name,
                "digest": digest,
                "endpoint": f"https://{name}.{digest}.local",
                "metadata": props.get("metadata", {}),
            },
        )


class LocalNode(Resource):
    name: pulumi.Output[str]
    digest: pulumi.Output[str]
    endpoint: pulumi.Output[str]
    metadata: pulumi.Output[dict[str, Any]]

    def __init__(
        self,
        resource_name: str,
        name: pulumi.Input[str],
        metadata: pulumi.Input[dict[str, Any]] | None = None,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__(
            LocalNodeProvider(),
            resource_name,
            {
                "name": name,
                "metadata": metadata or {},
                "digest": None,
                "endpoint": None,
            },
            opts,
        )


# 1. Two independent root resources (executed in parallel by the engine)
network = LocalNode("network", name="core-net", metadata={"cidr": "10.20.0.0/16"})
kms_key = LocalNode("kms-key", name="app-kms", metadata={"rotation": "90d"})

# 2. Dependent resource wired via implicit Output edges + explicit depends_on
app_service = LocalNode(
    "app-service",
    name=pulumi.Output.concat("svc-", network.digest),
    metadata={
        "network_id": network.id,
        "network_endpoint": network.endpoint,
    },
    opts=pulumi.ResourceOptions(
        depends_on=[kms_key],
        ignore_changes=["metadata"],
        replace_on_changes=["name"],
    ),
)

# 3. Combine outputs and a secret into a JSON payload
api_token = pulumi.Output.secret("tok_local_super_secret_991")

service_bundle = pulumi.Output.json_dumps({
    "service_id": app_service.id,
    "service_endpoint": app_service.endpoint,
    "kms_id": kms_key.id,
    "token": api_token,
})

# 4. Keyword Output.all() summary (plain non-secret fields)
summary = pulumi.Output.all(
    net=network.id,
    kms=kms_key.id,
    svc=app_service.endpoint,
).apply(lambda v: f"net={v['net']} kms={v['kms']} -> {v['svc']}")

pulumi.export("summary", summary)
pulumi.export("service_bundle", service_bundle)
```

Run `preview` first, then `up`, and inspect how `service_bundle` is masked because `api_token` tainted the `Output.json_dumps()` result:

```bash
pulumi stack init dev
pulumi preview
pulumi up --yes
pulumi stack output summary
pulumi stack output service_bundle --show-secrets
pulumi destroy --yes
```

During `pulumi preview`, `app_service.name` is unknown because `network.digest` is not computed until `network` is created. During `pulumi up`, `network` and `kms-key` run first, `app-service` runs after both finish, and `service_bundle` is stored encrypted in state with `[secret]` shown in standard CLI output.
