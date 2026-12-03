---
title: 'Automation API: drive pulumi up from Python'
---

# Automation API: drive pulumi up from Python

![Pulumi Automation API architecture where Python application code drives LocalWorkspace and Stack objects over the Pulumi CLI engine.](../../images/diagram-pulumi-automation-api.svg)

Running `pulumi up` in a terminal works when an engineer operates on a single stack. Platform teams, internal developer portals, and release orchestrators need something different: they need to create, configure, preview, update, and destroy stacks programmatically from application code without shelling out to fragile subprocesses and parsing stdout with regular expressions.

Pulumi's **Automation API** (`pulumi.automation`) wraps the Pulumi CLI engine behind typed Python objects—`LocalWorkspace` and `Stack`. Your Python service drives the exact same engine that powers the CLI, while receiving structured `EngineEvent` streams, typed `PreviewResult` and `UpResult` objects, and explicit exception classes when state locks collide.

## Architecture: Workspace, Stack, and Engine

The Automation API separates *where* a project lives and how it is configured from *which* stack instance is currently executing.

```text
Python Application (FastAPI / Typer / Worker)
   │
   ▼
pulumi.automation.Stack  ──▶  LocalWorkspace (plugins, env, Pulumi.yaml)
   │                               │
   └────────── gRPC / CLI ─────────┴──▶ Pulumi Engine ──▶ Provider Plugins
```

- **`LocalWorkspace`**: Represents the execution environment on disk—working directory, `PULUMI_BACKEND_URL` or `PULUMI_CONFIG_PASSPHRASE` environment variables, installed provider plugins, and `Pulumi.yaml` metadata.
- **`Stack`**: Binds a `Workspace` to a specific stack name (such as `dev` or `org/app/prod-us-east`) and exposes lifecycle methods: `preview()`, `up()`, `refresh()`, `destroy()`, `export_stack()`, `import_stack()`, and `cancel()`.

> [!NOTE]
> The Automation API still invokes the `pulumi` binary installed on `PATH` under the hood. It is not a pure-Python reimplementation of the engine; it is a strongly typed control plane over the CLI binary and its gRPC event stream.

## Inline Programs vs. Local and Git Project Programs

Automation API supports three ways to supply the infrastructure program that defines resources.

| Program source | Helper function | Best suited for |
| :--- | :--- | :--- |
| **Inline Python function** | `create_or_select_stack(stack_name, project_name, program=fn)` | Self-service APIs, dynamic topologies, test harnesses |
| **Local directory on disk** | `create_or_select_stack(stack_name, work_dir="./infra")` | Monorepos, existing `Pulumi.yaml` projects |
| **Remote Git repository** | `create_or_select_remote_stack(...)` or `LocalWorkspaceOptions(repo=...)` | GitOps runners pulling pinned commits or branches |

### Inline Programs

An inline program is a standard Python callable passed directly to `create_or_select_stack`. No `Pulumi.yaml` or `Pulumi.<stack>.yaml` needs to exist in advance; `LocalWorkspace` synthesizes a temporary project configuration in memory or in `work_dir`.

```python
import pulumi
from pulumi import automation as auto


def build_infra() -> None:
    cfg = pulumi.Config()
    env = cfg.require("environment")
    pulumi.export("active_environment", env)
    pulumi.export("service_url", f"https://{env}.internal.example.net")


stack = auto.create_or_select_stack(
    stack_name="staging",
    project_name="platform-app",
    program=build_infra,
)
```

Because `build_infra` is a closure in the same Python process, it can accept parameters via factory functions, read request payloads from an HTTP handler, and export outputs back to the caller.

### Local and Git Project Programs

When your infrastructure already lives in a directory with `Pulumi.yaml` and `__main__.py`, omit `program` and pass `work_dir`:

```python
from pulumi import automation as auto

stack = auto.create_or_select_stack(
    stack_name="prod",
    work_dir="/srv/repos/network-core",
)
```

For ephemeral CI workers or platform runners that clone a repository at a specific commit, pass `GitRepo` in `LocalWorkspaceOptions`:

```python
from pulumi import automation as auto

opts = auto.LocalWorkspaceOptions(
    repo=auto.GitRepo(
        url="https://github.com/example-org/infra-modules.git",
        project_path="services/cache",
        commit_hash="a1b2c3d4e5f6",
    )
)
ws = auto.LocalWorkspace(**vars(opts))
```

## Plugin Installation and Environment Isolation

A fresh container or worker rarely has provider plugins cached in `~/.pulumi/plugins`. Installing them explicitly through the workspace prevents race conditions when multiple requests start concurrently.

```python
from pulumi import automation as auto

ws = auto.LocalWorkspace(
    project_settings=auto.ProjectSettings(
        name="platform-app",
        runtime="python",
    ),
    env_vars={
        "PULUMI_BACKEND_URL": "file:///var/lib/pulumi-state",
        "PULUMI_CONFIG_PASSPHRASE": "dev-only-passphrase",
    },
)

ws.install_plugin("aws", "v6.60.0")
ws.install_plugin("random", "v4.16.8")
```

For private or air-gapped plugin registries, use `install_plugin_from_server("acme", "v1.2.0", "https://artifacts.internal.example.net/pulumi")`.

> [!TIP]
> Pin `env_vars` on `LocalWorkspace` rather than mutating `os.environ` globally. Process-wide `os.environ` edits leak backend URLs and passphrases across concurrent worker threads.

## Config and Secret Injection

Every stack operation reads typed configuration through `ConfigValue(value=..., secret=...)`. Marking `secret=True` encrypts the value using the stack's secrets provider before writing it to `Pulumi.<stack>.yaml` or the backend state.

```python
from pulumi import automation as auto

stack.set_all_config(
    {
        "environment": auto.ConfigValue(value="staging", secret=False),
        "aws:region": auto.ConfigValue(value="us-west-2", secret=False),
        "db_password": auto.ConfigValue(value="correct-horse-battery", secret=True),
    }
)
```

If a stack relies on an environment already managed by [Pulumi ESC](02-pulumi-esc.md), you can bind it programmatically with `stack.add_environments("org/shared-aws-dev")`.

## Streaming Events and Structured Results

In an interactive CLI, users watch resource diffs scroll by. In a platform API or CLI wrapper, you want both real-time progress events and a structured summary once the operation finishes.

### Streaming `EngineEvent` and `on_output`

Pass `on_output` for raw formatted CLI lines, and `on_event` for typed `EngineEvent` objects (`ResourcePreEvent`, `ResOutputsEvent`, `DiagnosticEvent`, `SummaryEvent`):

```python
from pulumi import automation as auto


def handle_event(event: auto.EngineEvent) -> None:
    if event.resource_pre_event:
        meta = event.resource_pre_event.metadata
        print(f"[start] {meta.op.value}: {meta.urn}")
    elif event.res_outputs_event:
        meta = event.res_outputs_event.metadata
        print(f"[done]  {meta.op.value}: {meta.urn}")
    elif event.diagnostic_event:
        diag = event.diagnostic_event
        if diag.severity in ("error", "warning"):
            print(f"[{diag.severity}] {diag.message.strip()}")
```

### Inspecting `PreviewResult` and `UpResult`

`stack.preview()` returns a `PreviewResult` containing `change_summary` (a dict mapping `create`, `update`, `delete`, `same` to counts). `stack.up()` returns an `UpResult` containing `summary` and `outputs`:

```python
preview = stack.preview(on_event=handle_event)
print("Planned changes:", preview.change_summary)

if preview.change_summary.get("delete", 0) > 0:
    raise RuntimeError("Refusing automated apply that deletes resources")

up_res = stack.up(on_output=print)
print("Result:", up_res.summary.result)
print("Resource counts:", up_res.summary.resource_changes)

url_output = up_res.outputs["service_url"]
print("Exported URL:", url_output.value, "secret?", url_output.secret)
```

For secret outputs (`url_output.secret == True`), `up_res.outputs["token"].value` contains the decrypted plaintext value in memory; avoid logging it verbatim.

## Handling `ConcurrentUpdateError` and `cancel()`

Two callers targeting the same stack simultaneously will collide on the backend state lock. The Automation API surfaces this as `auto.ConcurrentUpdateError`.

```python
import time
from pulumi import automation as auto

max_attempts = 3
for attempt in range(1, max_attempts + 1):
    try:
        result = stack.up()
        break
    except auto.ConcurrentUpdateError as err:
        if attempt == max_attempts:
            raise RuntimeError(f"Stack remained locked after {max_attempts} tries") from err
        print(f"Stack locked (attempt {attempt}), backing off: {err}")
        time.sleep(2 ** attempt)
```

When a deployment hangs or a user aborts an HTTP request, `stack.cancel()` releases the active update lock on the backend so subsequent runs can proceed.

> [!CAUTION]
> Calling `stack.cancel()` forcibly clears the lock while an update might still be in flight elsewhere. After canceling, always run `stack.refresh()` before the next `up()` to reconcile any partially created resources into state.

## Building Self-Service Platform APIs and CLIs

The Automation API pairs naturally with **Typer** for internal platform CLIs and **FastAPI** for self-service REST endpoints.

### FastAPI Endpoint Pattern

In an HTTP service, keep `up()` and `destroy()` off the main event loop or dispatch them to a background worker (Celery, RQ, or `BackgroundTasks`), because a cloud deployment can take several minutes:

```python
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel
from pulumi import automation as auto

app = FastAPI(title="Self-Service Sandbox API")


class SandboxRequest(BaseModel):
    owner: str
    ttl_hours: int = 8


def _provision_sandbox(stack_name: str, owner: str, ttl_hours: int) -> None:
    def program() -> None:
        import pulumi
        cfg = pulumi.Config()
        pulumi.export("owner", cfg.require("owner"))
        pulumi.export("ttl_hours", cfg.require_int("ttl_hours"))

    stack = auto.create_or_select_stack(
        stack_name=stack_name,
        project_name="sandbox-envs",
        program=program,
    )
    stack.set_all_config(
        {
            "owner": auto.ConfigValue(value=owner),
            "ttl_hours": auto.ConfigValue(value=str(ttl_hours)),
        }
    )
    stack.up()


@app.post("/sandboxes/{name}", status_code=202)
def create_sandbox(name: str, req: SandboxRequest, tasks: BackgroundTasks) -> dict[str, str]:
    if not name.isalnum():
        raise HTTPException(status_code=400, detail="Sandbox name must be alphanumeric")
    tasks.add_task(_provision_sandbox, f"sandbox-{name}", req.owner, req.ttl_hours)
    return {"status": "accepted", "stack": f"sandbox-{name}"}
```

### Typer CLI Pattern

A Typer wrapper turns a complex multi-stack sequence into a single audited command with opinionated guardrails:

```python
import typer
from pulumi import automation as auto

cli = typer.Typer(help="Internal platform deployment tool")


@cli.command()
def deploy(env: str, destroy: bool = False) -> None:
    stack = auto.select_stack(stack_name=env, work_dir="./infra")
    if destroy:
        typer.echo(f"Destroying stack {env}...")
        res = stack.destroy(on_output=typer.echo)
        typer.echo(f"Destroy summary: {res.summary.resource_changes}")
        return

    preview = stack.preview()
    typer.echo(f"Preview changes: {preview.change_summary}")
    up = stack.up(on_output=typer.echo)
    typer.echo(f"Outputs: { {k: v.value for k, v in up.outputs.items()} }")


if __name__ == "__main__":
    cli()
```

## Runnable Local Automation API Lab

This self-contained script uses a local `file://` backend, an inline Python program, and no cloud credentials. Save it as `auto_lab.py` and run it in a virtual environment with `pulumi` installed.

```python
"""Runnable local Automation API lab using a file:// backend."""

import os
import tempfile
import pulumi
from pulumi import automation as auto


def make_program(tier: str):
    def program() -> None:
        cfg = pulumi.Config()
        app_name = cfg.require("app_name")
        api_key = cfg.require_secret("api_key")

        pulumi.export("tier", tier)
        pulumi.export("endpoint", f"https://{app_name}.{tier}.local")
        pulumi.export("masked_check", api_key.apply(lambda k: f"len={len(k)}"))

    return program


def main() -> None:
    with tempfile.TemporaryDirectory() as state_dir:
        os.makedirs(state_dir, exist_ok=True)
        opts = auto.LocalWorkspaceOptions(
            project_settings=auto.ProjectSettings(name="auto-lab", runtime="python"),
            env_vars={
                "PULUMI_BACKEND_URL": f"file://{state_dir}",
                "PULUMI_CONFIG_PASSPHRASE": "local-lab-passphrase",
            },
        )

        stack = auto.create_or_select_stack(
            stack_name="dev",
            project_name="auto-lab",
            program=make_program("dev"),
            opts=opts,
        )

        stack.set_all_config(
            {
                "app_name": auto.ConfigValue(value="billing"),
                "api_key": auto.ConfigValue(value="super-secret-token", secret=True),
            }
        )

        print("--- Running Preview ---")
        preview = stack.preview()
        print("Change summary:", preview.change_summary)

        print("--- Running Up ---")
        up_res = stack.up(on_output=lambda msg: print(f"  {msg}", end=""))
        print("Status:", up_res.summary.result)
        for key, out in up_res.outputs.items():
            print(f"  output {key} = {out.value} (secret={out.secret})")

        print("--- Destroying Stack ---")
        stack.destroy()
        stack.workspace.remove_stack("dev")


if __name__ == "__main__":
    main()
```

Run the lab:

```bash
python -m venv .venv && source .venv/bin/activate
pip install pulumi
python auto_lab.py
```

The script initializes a temporary local backend, injects both plaintext and encrypted config, previews, applies, prints the structured outputs, and tears down the stack cleanly.

## Related Chapters

- [Configuration and Secrets](../01-foundations/03-configuration-and-secrets.md)
- [Unit Testing with Mocks](../01-foundations/05-unit-testing-with-mocks.md)
- [Pulumi ESC: environments, secrets, and dynamic credentials](02-pulumi-esc.md)
