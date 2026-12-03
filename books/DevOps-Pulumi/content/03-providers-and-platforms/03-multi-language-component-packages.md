---
title: Multi-Language Component Packages
---

# Multi-Language Component Packages

A standard `ComponentResource` written in Python can only be imported by other Python stacks. When platform teams build golden paths—such as a hardened EKS cluster, a compliant S3 bucket, or a standard microservice runtime—product teams using TypeScript, Go, or C# cannot import that Python module directly. **Multi-Language Component (MLC) packages** solve this by packaging components as Pulumi provider plugins that expose a language-neutral gRPC interface (`Construct`), letting any Pulumi language consume the component with native, strongly typed SDKs.

![Multi-Language Component Package architecture showing consumer SDKs in TypeScript, Go, or Python calling Construct over gRPC on a component provider plugin.](../../images/diagram-pulumi-mlc-package.svg)

## How Component Plugins Work (`Construct` gRPC RPC)

Unlike a regular library import that executes inside the consumer's process, a Multi-Language Component runs as an out-of-process **component provider plugin** managed by the Pulumi engine:

1. The consumer program (in TypeScript, Go, Python, or .NET) instantiates a generated component class.
2. The consumer SDK serializes the resource type token, inputs, and `ResourceOptions` into a `ConstructRequest` and sends it over gRPC to the Pulumi engine's resource monitor.
3. The Pulumi engine launches the component provider plugin binary (or script runtime) and forwards the `Construct` RPC.
4. Inside `Construct`, the component provider instantiates child resources (`aws.s3.BucketV2`, `k8s.apps.v1.Deployment`, etc.) with `parent=self`, sending `RegisterResource` calls back to the engine's resource monitor.
5. The component calls `self.register_outputs(...)` and returns a `ConstructResponse` containing the component's `urn` and output `state` properties, which the consumer SDK wraps in native `Output[T]` values.

Because child resources are registered back through the engine's resource monitor, `pulumi preview`, state encryption, CrossGuard policy enforcement, and dependency tracking work identically to native resources.

## `PulumiPlugin.yaml` and Schema Inference vs. Explicit `schema.json`

Every component provider plugin includes a `PulumiPlugin.yaml` manifest at its root so the Pulumi engine knows which runtime host to invoke when loading the plugin:

```yaml
# PulumiPlugin.yaml
runtime: python
```

Supported runtimes include `python`, `nodejs`, and `go`.

### Schema-Inferred Component Packages

Modern Pulumi (v3.150+) eliminates the need to author a verbose `schema.json` by hand for standard Python and TypeScript components. Instead, the Pulumi engine executes the plugin's schema-inference entrypoint (`GetSchema`) and derives the Pulumi Package Schema directly from your typed classes, `TypedDict` / interface definitions, and docstrings.

In Python, `pulumi.provider.experimental.component_provider_host` inspects your `ComponentResource` subclasses and their typed `Args` definitions to generate the schema automatically at `pulumi package add` or `pulumi package gen-sdk` time.

### Explicit `schema.json`

Reach for an explicit `schema.json` only when you need capabilities beyond automatic inference:

- Custom `language` projection overrides (for example, overriding Go module paths, C# namespaces, or Python snake_case mappings).
- Provider-level configuration (`config` block) or standalone provider `functions` (`Call` RPC) alongside components.
- Complex union types, discriminated enums, or custom resource `Create`/`Read`/`Update`/`Delete` lifecycle implementations.

## Consuming and Generating SDKs with `pulumi package`

Pulumi provides two primary CLI workflows for consuming Multi-Language Components:

### `pulumi package add`

`pulumi package add` fetches a component package from a local directory, a Git repository, or an OCI registry, generates typed SDK bindings directly into your project's `sdks/` directory, and records the dependency in `Pulumi.yaml`:

```bash
# Local component package during development
pulumi package add ../my-service-component

# Versioned Git repository
pulumi package add github.com/acme-platform/pulumi-service-component@v1.2.0

# OCI registry artifact
pulumi package add oci://ghcr.io/acme-platform/pulumi-service-component:1.2.0
```

Running `pulumi package add` updates `Pulumi.yaml` with a `packages:` entry so teammates and CI runners automatically restore the plugin and SDK bindings:

```yaml
packages:
  my-service: ../my-service-component
```

### `pulumi package gen-sdk`

When distributing pre-built SDKs to internal registries (npm, PyPI, or a private Go module proxy) rather than generating them per project, use `pulumi package gen-sdk`:

```bash
pulumi package gen-sdk ../my-service-component --language typescript --out ./dist/ts
pulumi package gen-sdk ../my-service-component --language go --out ./dist/go
pulumi package gen-sdk ../my-service-component --language python --out ./dist/py
```

## Versioning and Distribution

Treat component packages as versioned platform APIs:

- **Git tags (`v1.0.0`, `v1.1.0`):** Pin consumers to semantic version tags (`github.com/org/repo@v1.2.0`). Include a lockfile (`requirements.txt` or `uv.lock` for Python; `package-lock.json` for Node.js) inside the plugin repo so the plugin runtime dependencies remain reproducible.
- **OCI registries (`ghcr.io`, ECR, GAR):** Package the component plugin as an OCI artifact (`pulumi package publish`). OCI distribution avoids requiring consumer CI runners to hold Git SSH keys or clone full source repositories, and provides immutable digest pinning.

> [!WARNING]
> Always bump the major version when renaming component inputs, changing required fields, or altering child resource logical names. Changing a child resource's logical name inside a component alters its URN and triggers a delete-and-recreate in every consumer stack.

## Handling `Input[T]` and `Output[T]` Across Language Boundaries

When a consumer passes an `Output[T]` (such as a VPC ID or cluster endpoint whose value is unknown during `pulumi preview`) into a component package, the gRPC boundary preserves its `Output` status:

1. **Never unwrap inputs synchronously.** Inside `Construct`, inputs declared as `pulumi.Input[str]` may arrive as `Output[str]` containing unknown values during preview. Always transform them with `.apply(...)` or `pulumi.Output.concat(...)`.
2. **Propagate `ResourceOptions` to children.** Pass `opts=pulumi.ResourceOptions(parent=self)` to every child resource so the component tree hierarchy and explicit `provider` / `providers` mappings flow down from the consumer.
3. **Declare outputs as `pulumi.Output[T]` attributes.** Annotate output properties on the component class and call `self.register_outputs({...})` at the end of `__init__` so the engine serializes them back to the consumer language's `Output[T]`.

```python
from typing import TypedDict
import pulumi


class ServiceArgs(TypedDict):
    name: pulumi.Input[str]
    port: pulumi.Input[int]


class ServiceComponent(pulumi.ComponentResource):
    endpoint: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        args: ServiceArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("acme:platform:ServiceComponent", name, {}, opts)

        # Safe across language boundaries even when args["name"] is unknown at preview
        self.endpoint = pulumi.Output.all(args["name"], args["port"]).apply(
            lambda v: f"https://{v[0]}.internal:{v[1]}"
        )

        self.register_outputs({"endpoint": self.endpoint})
```

## Runnable Local Component Package Example

This complete example builds a schema-inferred Python component package (`acme-config`) and consumes it from a TypeScript Pulumi project via `pulumi package add`—zero cloud credentials required.

### 1. Create the Component Provider Plugin

Directory layout:

```text
acme-config/
├── PulumiPlugin.yaml
├── pyproject.toml
├── __main__.py
└── config_bundle.py
```

`acme-config/PulumiPlugin.yaml`:

```yaml
runtime: python
```

`acme-config/pyproject.toml`:

```toml
[project]
name = "acme-config"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = [
    "pulumi>=3.150.0,<4.0.0",
]
```

`acme-config/config_bundle.py`:

```python
import json
from typing import TypedDict
import pulumi


class ConfigBundleArgs(TypedDict):
    environment: pulumi.Input[str]
    service_name: pulumi.Input[str]
    replicas: pulumi.Input[int]


class ConfigBundle(pulumi.ComponentResource):
    """Generates a standardized service configuration payload across languages."""

    rendered_json: pulumi.Output[str]
    config_key: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        args: ConfigBundleArgs,
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        super().__init__("acme-config:index:ConfigBundle", name, {}, opts)

        self.config_key = pulumi.Output.concat(
            args["environment"], "/", args["service_name"], "/config.json"
        )

        self.rendered_json = pulumi.Output.all(
            args["environment"], args["service_name"], args["replicas"]
        ).apply(
            lambda v: json.dumps(
                {
                    "environment": v[0],
                    "service": v[1],
                    "replicas": v[2],
                    "managedBy": "acme-config",
                }
            )
        )

        self.register_outputs(
            {
                "rendered_json": self.rendered_json,
                "config_key": self.config_key,
            }
        )
```

`acme-config/__main__.py`:

```python
from pulumi.provider.experimental import component_provider_host
from config_bundle import ConfigBundle

if __name__ == "__main__":
    component_provider_host(name="acme-config", components=[ConfigBundle])
```

### 2. Consume the Component from TypeScript

Create a sibling TypeScript project (`consumer-ts/`) and link the local component package:

```bash
mkdir consumer-ts && cd consumer-ts
pulumi login --local
pulumi new typescript --yes
pulumi package add ../acme-config
```

`pulumi package add ../acme-config` inspects `acme-config`, infers its schema from `ConfigBundle` and `ConfigBundleArgs`, and generates typed TypeScript bindings under `sdks/acme-config/`.

Update `consumer-ts/index.ts`:

```typescript
import * as pulumi from "@pulumi/pulumi";
import * as acme from "@pulumi/acme-config";

const bundle = new acme.ConfigBundle("orders-bundle", {
    environment: pulumi.getStack(),
    serviceName: "orders-api",
    replicas: 3,
});

export const configKey = bundle.configKey;
export const renderedJson = bundle.renderedJson;
```

Run `pulumi up --yes` in `consumer-ts/`:

```bash
pulumi up --yes
pulumi stack output configKey
pulumi stack output renderedJson
```

The TypeScript consumer invokes the Python `ConfigBundle` component over gRPC `Construct`, resolves `Output` inputs across the language boundary, and exports strongly typed outputs (`dev/orders-api/config.json` and the JSON payload) without any hand-written `schema.json`.
