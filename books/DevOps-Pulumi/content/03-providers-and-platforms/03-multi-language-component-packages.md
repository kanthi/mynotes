---
title: Multi-Language Component Packages
---

# Multi-Language Component Packages

Writing a `ComponentResource` in Python ([Component Resources](../01-foundations/06-component-resources.md)) eliminates duplication across Python stacks, but large engineering organizations rarely standardize on a single language. The platform team might build hardened networking and Kubernetes abstractions in Python or Go, while product teams write their services in TypeScript, .NET, or Java. **Pulumi Multi-Language Component (MLC) Packages** let you implement a component once in one canonical codebase and automatically generate native, strongly typed SDKs for every Pulumi language.

![Multi-Language Component Package architecture showing consumer SDKs in TypeScript, Go, or Python invoking Construct over gRPC on the component plugin, which registers child provider resources.](../../images/diagram-pulumi-mlc-package.svg)

## How Pulumi Component Packages work

Because the Pulumi deployment engine communicates over gRPC, a `ComponentResource` does not have to execute inside the same language runtime as the stack consuming it:

1. **Package author** creates a directory anchored by `PulumiPlugin.yaml` containing typed `ComponentResource` subclasses.
2. **Schema inference & SDK generation**: Pulumi inspects the component's type annotations (`TypedDict`, `pulumi.Input[...]`, `pulumi.Output[...]`, and docstrings) to synthesize a language-neutral **Pulumi Package Schema**, or you can supply an explicit `schema.json` for advanced custom protocols.
3. **Consumer installation**: Product teams run `pulumi package add <git-url-or-local-path>`. Pulumi generates a typed local SDK directly in their project (`sdks/<package>/`) with full IDE autocomplete.
4. **Runtime execution (`Construct` RPC)**: When the consumer runs `pulumi preview` or `pulumi up`, the engine starts the component plugin, sends inputs via the `Construct` RPC, lets the component register its child resources with `parent=self`, and returns the resolved URN and component outputs back to the consumer's language host.

| Sharing approach | Best for | Trade-offs |
| :--- | :--- | :--- |
| **Plain Python wheel (`pip install`)** | All teams already use Python | Cannot be imported from TypeScript, Go, .NET, or Java |
| **Source-based Component Package (`PulumiPlugin.yaml`)** | Platform teams sharing components across 2+ languages | Requires Pulumi CLI v3.150+ and the plugin runtime installed where `pulumi` runs |
| **Prebuilt binary / Schema-driven MLC** | Distributed public providers or compiled Go plugins | Highest control over schema, requires maintaining `schema.json` and release binaries |

## Anatomy of a Python Component Package

A source-based Python component package requires just three files: `PulumiPlugin.yaml`, `requirements.txt`, and `__main__.py` (or a package module).

### 1. `PulumiPlugin.yaml`

```yaml
runtime: python
```

### 2. Typed inputs and outputs (`__main__.py`)

Pulumi's Python package analyzer extracts the component schema from **standard Python type hints**, `TypedDict` input structures, and `pulumi.ComponentResource` subclasses:

```python
"""__main__.py — Canonical Multi-Language Component Package entry point."""
from typing import Optional, TypedDict
import pulumi
from pulumi.provider.experimental import component_provider_host
import pulumi_random as random


class ServiceIdentityArgs(TypedDict):
    service_name: pulumi.Input[str]
    """Logical name of the microservice requesting credentials."""
    password_length: Optional[pulumi.Input[int]]
    """Generated token length (defaults to 24)."""


class ServiceIdentity(pulumi.ComponentResource):
    """Provisions a deterministic service handle and secret API token."""

    username: pulumi.Output[str]
    api_token: pulumi.Output[str]

    def __init__(
        self,
        name: str,
        args: ServiceIdentityArgs,
        opts: Optional[pulumi.ResourceOptions] = None,
    ) -> None:
        super().__init__("acme-identity:index:ServiceIdentity", name, {}, opts)
        child_opts = pulumi.ResourceOptions(parent=self)

        length = args.get("password_length") or 24

        pet = random.RandomPet(
            f"{name}-handle",
            length=2,
            separator="-",
            opts=child_opts,
        )
        token = random.RandomPassword(
            f"{name}-token",
            length=length,
            special=False,
            opts=child_opts,
        )

        self.username = pulumi.Output.format(
            "{0}-{1}",
            args["service_name"],
            pet.id,
        )
        self.api_token = pulumi.Output.secret(token.result)

        self.register_outputs({
            "username": self.username,
            "api_token": self.api_token,
        })


if __name__ == "__main__":
    component_provider_host(
        name="acme-identity",
        components=[ServiceIdentity],
    )
```

> [!IMPORTANT]
> **Cross-language type discipline**
>
> Stick to types that map cleanly across TypeScript, Go, Python, .NET, and Java: primitives (`str`, `int`, `float`, `bool`), `list[...]`, `dict[str, ...]`, `Optional[...]`, `pulumi.Input[...]`, `pulumi.Output[...]`, and `TypedDict` structs. Avoid passing Python callables, `Any`, or custom dataclasses with methods in your public `Args` signature.

## Generating SDKs and consuming packages across languages

With `PulumiPlugin.yaml` and `component_provider_host` in place, consumers add your component package using Git tags or a local path:

```bash
# Consume a local component package inside a TypeScript, Go, or Python project
pulumi package add ../acme-identity

# Or consume a versioned Git release directly
pulumi package add https://github.com/acme/pulumi-acme-identity.git@v1.2.0
```

`pulumi package add` inspects the component's schema, generates a native SDK under `sdks/acme-identity/`, and records the package reference in `Pulumi.yaml`:

```yaml
# Consumer's Pulumi.yaml (auto-updated by pulumi package add)
name: billing-service
runtime: nodejs
packages:
  acme-identity: https://github.com/acme/pulumi-acme-identity.git@v1.2.0
```

A TypeScript team can now instantiate your Python-authored `ServiceIdentity` component with full type checking and autocomplete:

```ts
import * as pulumi from "@pulumi/pulumi";
import * as acme from "./sdks/acme-identity";

const creds = new acme.ServiceIdentity("billing", {
    serviceName: "billing-api",
    passwordLength: 32,
});

export const serviceUser = creds.username;
export const apiToken = creds.apiToken;
```

Notice how Pulumi automatically translates Python's `snake_case` field names (`service_name`, `password_length`) into idiomatic TypeScript `camelCase` (`serviceName`, `passwordLength`) and Go `PascalCase` (`ServiceName`, `PasswordLength`) during SDK generation.

## Versioning and release hygiene

- **Semantic versioning**: Tag package releases (`v1.0.0`, `v1.1.0`) and never overwrite an existing Git tag. Adding an optional `Input` field is backwards-compatible; renaming a component type token or removing an output is a breaking major release.
- **Inspect the inferred schema on every PR**: Run `pulumi package get-schema ./acme-identity > schema.json` in CI and diff it on pull requests so accidental signature changes show up clearly in code review.
- **Include `requirements.txt` (or `pyproject.toml`)**: Pin provider dependencies (such as `pulumi-random>=4.16,<5`) inside the component package so consumer stacks run deterministically.

## Hands-on lab: inspect schema inference and generate a multi-language SDK locally

In this lab you will build the `acme-identity` Python component package locally, verify its inferred Pulumi Package Schema, and generate a native TypeScript SDK using `pulumi package gen-sdk` — all offline with zero cloud credentials.

### Step 1: Create the component package directory

```bash
mkdir -p ~/pulumi-labs/14-mlc-package/acme-identity
cd ~/pulumi-labs/14-mlc-package/acme-identity
```

Create `PulumiPlugin.yaml`:

```yaml
runtime: python
```

Create `requirements.txt`:

```text
pulumi>=3.150,<4
pulumi-random>=4.16,<5
```

Install the dependencies into the package's `venv` and save the `ServiceIdentity` implementation above as `__main__.py`:

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
```

### Step 2: Inspect the inferred Pulumi Package Schema

```bash
cd ~/pulumi-labs/14-mlc-package
pulumi package get-schema ./acme-identity > schema.json
python3 -m json.tool schema.json | head -n 45
```

Verify that `schema.json` lists `"acme-identity:index:ServiceIdentity"` under `"resources"` with `serviceName` (required `string`), `passwordLength` (optional `integer`), and outputs `username` and `apiToken`.

### Step 3: Generate a typed TypeScript SDK from the Python component

```bash
pulumi package gen-sdk ./acme-identity --language typescript --out ./generated-sdks
ls -la ./generated-sdks/typescript/
cat ./generated-sdks/typescript/serviceIdentity.ts
```

Observe that `serviceIdentity.ts` exposes `ServiceIdentityArgs` with camelCase properties (`serviceName: pulumi.Input<string>`, `passwordLength?: pulumi.Input<number>`) and docstrings preserved straight from your Python `TypedDict`!

### Step 4: Clean up

```bash
rm -rf ~/pulumi-labs/14-mlc-package
```

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Using `Any` or untyped `dict` in `Args` | Schema analyzer fails or generates untyped `Record<string, any>` SDKs | Define explicit `TypedDict` classes with `pulumi.Input[...]` annotations |
| Forgetting to annotate output attributes on the `ComponentResource` class | Generated SDK omits component output properties | Declare `attr: pulumi.Output[...]` class annotations and call `self.register_outputs(...)` |
| Mutating existing Git version tags (`v1.0.0`) | Cached consumer plugins fail checksum or drift silently | Always bump semantic versions cleanly (`v1.0.1`, `v1.1.0`) |
| Calling `super().__init__` with a mismatched package prefix | Schema validation or URN resolution errors | Match `"<pkg-name>:index:<ClassName>"` to your package's `name` in `component_provider_host` |

## Summary

- **Multi-Language Component Packages** let platform teams author `ComponentResource` abstractions once in Python or Go and publish native SDKs for every Pulumi language.
- Use `PulumiPlugin.yaml`, `TypedDict` inputs, annotated `pulumi.Output[...]` properties, and `component_provider_host(...)` so Pulumi infers the package schema automatically.
- Inspect schemas with `pulumi package get-schema` and generate or consume SDKs via `pulumi package gen-sdk` and `pulumi package add`.

## Sources

- [Pulumi Components & Packages](https://www.pulumi.com/docs/iac/concepts/components/)
- [Authoring a Pulumi Component Package](https://www.pulumi.com/docs/iac/guides/building-extending/components/build-a-component/)
- [`pulumi package` CLI Reference](https://www.pulumi.com/docs/iac/cli/commands/pulumi_package/)
