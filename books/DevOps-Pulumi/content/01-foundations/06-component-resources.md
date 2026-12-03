---
title: Component Resources
---

# Component Resources

As infrastructure grows beyond a handful of resources, duplicating VPCs, subnets, IAM policies, and monitoring alarms across stacks creates configuration drift. `pulumi.ComponentResource` lets you encapsulate a cohesive group of child resources behind a typed Python class with clean inputs, validated defaults, and exported outputs—without introducing an external module registry or separate DSL.

![ComponentResource URN tree showing the Stack root parenting ServiceVpc, which parents child resources via parent=self and calls register_outputs.](../../images/diagram-pulumi-component-tree.svg)

## Anatomy of `pulumi.ComponentResource`

Unlike a `CustomResource` (which maps to a single cloud API object managed by a provider), a `ComponentResource` is a logical container node in the Pulumi state tree. It has no cloud-side CRUD lifecycle of its own; instead, it parents child resources and aggregates their outputs.

A minimal `ComponentResource` follows four steps:

1. Subclass `pulumi.ComponentResource`.
2. Call `super().__init__(type_token, name, props, opts)` **first**.
3. Instantiate child resources with `pulumi.ResourceOptions(parent=self)`.
4. Call `self.register_outputs({...})` at the end of `__init__` so the engine knows the component's construction is complete and records its outputs in state.

```python
import pulumi


class ServiceVpc(pulumi.ComponentResource):
    vpc_id: pulumi.Output[str]
    subnet_ids: pulumi.Output[list[str]]

    def __init__(
        self,
        name: str,
        cidr_block: pulumi.Input[str],
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("platform:network:ServiceVpc", name, None, opts)

        child_opts = pulumi.ResourceOptions(parent=self)
        # Child resources pass opts=child_opts so their URNs nest under ServiceVpc
        ...

        self.register_outputs({
            "vpc_id": self.vpc_id,
            "subnet_ids": self.subnet_ids,
        })
```

### Type token naming (`<pkg>:<mod>:<Type>`)

Every `ComponentResource` requires a three-part type token of the form `<package>:<module>:<Type>`:

- **`<package>`**: Your organization, platform, or library namespace (for example, `platform` or `acme`). Never reuse official provider namespaces like `aws` or `gcp`.
- **`<module>`**: Logical subsystem (`network`, `compute`, `data`, or `index` when uncategorized).
- **`<Type>`**: PascalCase class name (`ServiceVpc`, `PostgresCluster`).

Pulumi embeds this type token into the URN of the component and every child resource beneath it. Changing the type token later changes the URN, which triggers replacement unless you declare an `Alias`.

## `parent=self` and URN propagation

Every resource in a Pulumi stack has a globally unique URN:

```text
urn:pulumi:<stack>::<project>::<type-hierarchy>::<name>
```

When a child resource passes `parent=self` inside `ServiceVpc("core")`, Pulumi concatenates the parent's type into the child's URN:

```text
urn:pulumi:prod::api::pulumi:pulumi:Stack::api-prod
└── urn:pulumi:prod::api::platform:network:ServiceVpc::core
    ├── urn:pulumi:prod::api::platform:network:ServiceVpc$aws:ec2/vpc:Vpc::core-vpc
    └── urn:pulumi:prod::api::platform:network:ServiceVpc$aws:ec2/subnet:Subnet::core-subnet-a
```

This nesting gives you three immediate benefits:

- **Namespace isolation**: Two instances `ServiceVpc("ingress")` and `ServiceVpc("workers")` can create child resources with identical internal suffixes without URN collisions if you prefix child names with `{name}-` or rely on distinct parent URNs.
- **Readable diffs**: `pulumi preview` and the Pulumi Console render the resource tree hierarchically, collapsing or expanding components cleanly.
- **Component-level `depends_on`**: Passing `depends_on=[service_vpc]` on a downstream resource automatically waits for every child inside `ServiceVpc` to finish.

## `self.register_outputs()`

Calling `self.register_outputs({...})` at the end of `__init__` signals two things to the Pulumi engine:

1. **Output persistence**: The listed `Output[T]` values are serialized into the component's state entry and displayed in stack previews and Pulumi Cloud.
2. **Completion barrier**: Downstream resources that `depends_on=[component]` wait until all outputs passed to `register_outputs`—and all child resources—have settled.

> [!WARNING]
> Forgetting `self.register_outputs({})` leaves the component's registration open in the engine until the program exits, which can cause `depends_on=[component]` edges or preview output rendering to behave inconsistently. Even if a component exports no values, always call `self.register_outputs({})`.

## Propagating caller options with `ResourceOptions.merge()`

Callers of your component may pass `opts=ResourceOptions(provider=west_provider, protect=True, depends_on=[...])`. If you construct `child_opts = pulumi.ResourceOptions(parent=self)` without considering `opts`, caller-supplied options like `protect` or `provider` are **not** automatically forwarded to custom child resources unless you merge or inherit them carefully.

Use `pulumi.ResourceOptions.merge(opts, pulumi.ResourceOptions(parent=self))` to combine caller options with `parent=self` cleanly:

```python
child_opts = pulumi.ResourceOptions.merge(
    opts,
    pulumi.ResourceOptions(parent=self),
)
```

Be aware of one subtlety with `ResourceOptions.merge`: if the caller passed `opts=ResourceOptions(aliases=[...])` or `opts=ResourceOptions(depends_on=[...])` meant for the component itself, merging `opts` directly onto every child would attach the component's aliases to each child. For `provider`, `providers`, `protect`, and `custom_timeouts`, passing `opts` to `super().__init__(..., opts)` already propagates `provider`/`providers` down the parent chain in Pulumi. Use `ResourceOptions.merge` selectively when you want specific child overrides (like `additional_secret_outputs` or `ignore_changes`) layered on top of a base option object:

```python
base_child_opts = pulumi.ResourceOptions(parent=self, protect=protect_children)
bucket_opts = pulumi.ResourceOptions.merge(
    base_child_opts,
    pulumi.ResourceOptions(ignore_changes=["tags"]),
)
```

## `transforms` vs legacy `transformations`

Transforms let a component (or stack) intercept every child resource before its `RegisterResource` call reaches the engine—ideal for enforcing organization-wide tags, KMS keys, or `protect=True` without editing every child constructor.

Python 3.12+ and modern Pulumi SDKs (`pulumi >= 3.100`) provide `transforms` using `pulumi.ResourceTransformArgs` and `pulumi.ResourceTransformResult`, which support both synchronous and `async` callbacks:

```python
import pulumi


def enforce_tags_transform(
    args: pulumi.ResourceTransformArgs,
) -> pulumi.ResourceTransformResult | None:
    if args.type_.startswith("custom:") or args.type_.startswith("aws:"):
        props = dict(args.props)
        existing_tags = dict(props.get("tags") or {})
        existing_tags.setdefault("managed-by", "pulumi")
        props["tags"] = existing_tags
        return pulumi.ResourceTransformResult(props=props, opts=args.opts)
    return None
```

Attach `transforms=[enforce_tags_transform]` in `ResourceOptions`:

```python
super().__init__(
    "platform:network:ServiceVpc",
    name,
    None,
    pulumi.ResourceOptions.merge(
        opts,
        pulumi.ResourceOptions(transforms=[enforce_tags_transform]),
    ),
)
```

| Feature | `transforms` (`ResourceTransformArgs`) | Legacy `transformations` (`ResourceTransformationArgs`) |
| :--- | :--- | :--- |
| **Status** | Current standard (`pulumi >= 3.100`) | Deprecated legacy API |
| **Async support** | Supports `async def` callbacks | Synchronous only |
| **Cross-language** | Works across Python, TypeScript, Go, .NET, and MLCs | Language-local only |
| **Return type** | `ResourceTransformResult(props=..., opts=...)` or `None` | `ResourceTransformationResult(props=..., opts=...)` or `None` |

> [!TIP]
> Return `None` from a transform when the resource does not need modification. Returning `None` avoids unnecessary copies of `props` and `opts`.

## Zero-downtime refactoring with `Alias`

Refactoring flat stack resources into a `ComponentResource`—or renaming a resource—changes its URN. Without an alias, Pulumi treats the new URN as a brand-new resource to **create** and the old URN as an orphaned resource to **delete**, which can destroy stateful databases, buckets, or VPCs.

`pulumi.Alias` maps the old URN to the new resource in state without recreating anything in the cloud:

- **`Alias(parent=pulumi.root_stack_resource)`**: Use when moving a previously top-level resource inside a `ComponentResource` (`parent=self`).
- **`Alias(name="old-name")`**: Use when renaming a resource's logical name.
- **`Alias(type_="old:pkg:Type")`**: Use when changing a resource's type token.

```python
# Before refactoring: top-level resource in __main__.py
# db = Database("primary-db", ...)
# Old URN: urn:pulumi:prod::app::custom:data:Database::primary-db

# After refactoring: moved inside DataPlatform("core") and renamed to "core-db"
class DataPlatform(pulumi.ComponentResource):
    def __init__(self, name: str, opts: pulumi.ResourceOptions | None = None) -> None:
        super().__init__("platform:data:DataPlatform", name, None, opts)

        self.db = Database(
            f"{name}-db",
            opts=pulumi.ResourceOptions(
                parent=self,
                aliases=[
                    pulumi.Alias(
                        name="primary-db",
                        parent=pulumi.root_stack_resource,
                    )
                ],
            ),
        )
        self.register_outputs({"db_id": self.db.id})
```

During `pulumi preview`, Pulumi matches the `Alias` against the existing state entry, updates the URN in state in-place, and reports `0 to create, 0 to destroy`. Once all stacks have applied the state migration, you can keep or remove the `Alias` safely.

## Runnable `ComponentResource` local lab

This self-contained lab uses `pulumi.dynamic.Resource` to build a `ServiceStack` component with `parent=self`, a `transforms` callback that injects mandatory tags onto every child, `ResourceOptions.merge()`, and `self.register_outputs()`.

Create a project directory and initialize a local stack:

```bash
mkdir pulumi-component-lab && cd pulumi-component-lab
pulumi login --local
python3 -m venv venv && source venv/bin/activate
pip install pulumi
```

Create `Pulumi.yaml`:

```yaml
name: pulumi-component-lab
runtime:
  name: python
  options:
    virtualenv: venv
description: Local ComponentResource and transforms lab
```

Create `__main__.py`:

```python
import hashlib
import json
from typing import Any
import pulumi
from pulumi.dynamic import CreateResult, Resource, ResourceProvider


class LocalItemProvider(ResourceProvider):
    def create(self, props: dict[str, Any]) -> CreateResult:
        digest = hashlib.sha256(json.dumps(props, sort_keys=True).encode()).hexdigest()[:10]
        return CreateResult(
            id_=f"{props['label']}-{digest}",
            outs={
                "label": props["label"],
                "tags": props.get("tags", {}),
                "endpoint": f"https://{props['label']}.internal/{digest}",
            },
        )


class LocalItem(Resource):
    label: pulumi.Output[str]
    tags: pulumi.Output[dict[str, str]]
    endpoint: pulumi.Output[str]

    def __init__(
        self,
        resource_name: str,
        label: pulumi.Input[str],
        tags: pulumi.Input[dict[str, str]] | None = None,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__(
            LocalItemProvider(),
            resource_name,
            {"label": label, "tags": tags or {}, "endpoint": None},
            opts,
        )


def add_governance_tags(
    args: pulumi.ResourceTransformArgs,
) -> pulumi.ResourceTransformResult | None:
    # Apply standard governance tags to every dynamic child resource
    if args.type_.startswith("pulumi-python:dynamic:"):
        props = dict(args.props)
        merged_tags = {"managed-by": "pulumi", "component": "ServiceStack"}
        merged_tags.update(props.get("tags") or {})
        props["tags"] = merged_tags
        return pulumi.ResourceTransformResult(props=props, opts=args.opts)
    return None


class ServiceStack(pulumi.ComponentResource):
    vpc: LocalItem
    app: LocalItem
    app_endpoint: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        env: str,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        component_opts = pulumi.ResourceOptions.merge(
            opts,
            pulumi.ResourceOptions(transforms=[add_governance_tags]),
        )
        super().__init__("platform:core:ServiceStack", name, None, component_opts)

        base_child_opts = pulumi.ResourceOptions(parent=self)

        self.vpc = LocalItem(
            f"{name}-vpc",
            label=f"{name}-vpc-{env}",
            tags={"env": env},
            opts=base_child_opts,
        )

        app_opts = pulumi.ResourceOptions.merge(
            base_child_opts,
            pulumi.ResourceOptions(depends_on=[self.vpc]),
        )
        self.app = LocalItem(
            f"{name}-app",
            label=pulumi.Output.concat(name, "-api-", env),
            tags={"env": env, "tier": "backend"},
            opts=app_opts,
        )

        self.app_endpoint = self.app.endpoint
        self.register_outputs({
            "vpc_id": self.vpc.id,
            "app_endpoint": self.app_endpoint,
            "app_tags": self.app.tags,
        })


service = ServiceStack("orders", env="dev")

pulumi.export("app_endpoint", service.app_endpoint)
pulumi.export("app_tags", service.app.tags)
```

Run the lab and inspect the hierarchical URN tree and transform-injected tags:

```bash
pulumi stack init dev
pulumi up --yes
pulumi stack --show-urns
pulumi stack output app_tags
pulumi destroy --yes
```

In `pulumi stack --show-urns`, `platform:core:ServiceStack::orders` appears as the parent node, with `orders-vpc` and `orders-app` nested underneath it, and `app_tags` includes both `"managed-by": "pulumi"` and `"component": "ServiceStack"` injected by `add_governance_tags`.
