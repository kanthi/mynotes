---
title: Install the CLI, create a project, and run your first preview
---

# Install the CLI, create a project, and run your first preview

Pulumi separates infrastructure authoring from execution through a client-server architecture. You write infrastructure definitions in a general-purpose programming language such as Python, and the `pulumi` CLI orchestrates a deployment engine that evaluates your program, computes diffs against stored state, and drives cloud provider plugins over gRPC.

![Pulumi infrastructure lifecycle showing pulumi new, preview, up, refresh, and destroy interacting with the stack state checkpoint and live cloud resources.](../../images/diagram-pulumi-lifecycle.svg)

## Installing the CLI and language runtime

The `pulumi` CLI is a standalone binary that bundles the deployment engine, state-backend clients, and plugin manager. Language SDKs (`pulumi` on PyPI) and provider SDKs (`pulumi-aws`, `pulumi-random`, and others) are installed per project inside a virtual environment rather than globally.

### Installing on Linux and macOS

Install the CLI with the official installer or Homebrew, then verify both the binary and your Python toolchain:

```bash
# Linux / macOS official installer
curl -fsSL https://get.pulumi.com | sh

# macOS / Linuxbrew alternative
brew install pulumi/tap/pulumi

# Verify CLI and environment diagnostics
pulumi version
pulumi about
```

For Python projects, install `uv` (version 0.4 or newer recommended) alongside Python 3.10+. Using `uv` gives Pulumi deterministic dependency resolution via `uv.lock`, isolated `.venv` environments, and fast cold starts in CI runners.

```bash
# Install uv if not already present
curl -LsSf https://astral.sh/uv/install.sh | sh
uv --version
python3 --version
```

### How the engine talks to Python

When you run `pulumi preview` or `pulumi up`, the CLI does not import your Python code directly. Instead, it:

1. Launches `pulumi-language-python` as a local gRPC language host, pointing it at the project's virtual environment.
2. Starts a resource monitor gRPC server inside the engine.
3. Executes `__main__.py`; every resource constructor (`random.RandomPet(...)`) sends an asynchronous `RegisterResource` RPC to the monitor.
4. Spawns the required provider binaries (`pulumi-resource-random`, `pulumi-resource-aws`) as separate gRPC processes to execute `Check`, `Diff`, `Create`, `Update`, `Read`, and `Delete`.

> [!NOTE]
> Because resource constructors only register intent with the engine rather than calling cloud APIs synchronously, `pulumi preview` can evaluate your entire Python program—including loops, conditionals, and helper functions—without mutating live infrastructure.

## The plugin cache (`~/.pulumi/plugins`)

Provider binaries and language hosts are versioned independently from the CLI and cached under `~/.pulumi/plugins/` (or `$PULUMI_HOME/plugins/` if `PULUMI_HOME` is set). When a Python package such as `pulumi-random==4.16.7` is imported at runtime, it tells the engine which plugin name and version it requires. If that binary is missing from `~/.pulumi/plugins/`, the CLI downloads it from the Pulumi plugin registry or GitHub releases on demand.

Inspect and manage cached plugins directly with `pulumi plugin`:

```bash
# List installed language and resource plugins
pulumi plugin ls

# Pre-install a specific provider plugin (useful in Docker builds or CI caches)
pulumi plugin install resource random v4.16.7

# Remove unused plugin versions to reclaim disk space
pulumi plugin rm resource random 4.15.0 --yes
```

```text
~/.pulumi/
├── credentials.json          # Active backend URL and auth tokens
├── workspaces/               # Per-project local workspace metadata
└── plugins/
    ├── language-python-v3.145.0/
    │   └── pulumi-language-python
    └── resource-random-v4.16.7/
        └── pulumi-resource-random
```

> [!TIP]
> In CI pipelines or air-gapped environments, set `PULUMI_HOME` to a persistent cache directory and run `pulumi plugin install` during image builds. Skipping on-demand downloads eliminates GitHub rate-limit failures during parallel deployments.

## Selecting a state backend

Every Pulumi stack persists a JSON state checkpoint recording managed resource URNs, physical provider IDs, inputs, outputs, and dependency edges. Before creating a stack, you choose which backend stores those checkpoints.

| Backend | Login command / URL | Locking & history | Typical use case |
| :--- | :--- | :--- | :--- |
| Pulumi Cloud | `pulumi login` | Built-in lease locks, audit log, RBAC | Team production and managed secrets |
| Local filesystem | `pulumi login --local` (`file://~/.pulumi`) | Local lock files, backup snapshots | Laptop labs, offline testing |
| Project-local directory | `pulumi login file://./.pulumi-state` | Local lock files in repo/workspace | Self-contained reproducible demos |
| Amazon S3 | `pulumi login s3://my-state-bucket` | S3 object lock files, versioning | Self-hosted AWS environments |
| Google Cloud Storage | `pulumi login gs://my-state-bucket` | GCS object lock files, versioning | Self-hosted GCP environments |
| Azure Blob Storage | `pulumi login azblob://my-container` | Blob lock files, versioning | Self-hosted Azure environments |
| PostgreSQL | `pulumi login postgres://user:pass@host/db` | Database-backed state storage | On-premises or air-gapped clusters |

### Non-interactive DIY backends and `PULUMI_CONFIG_PASSPHRASE`

Managed Pulumi Cloud provides a default per-stack encryption service automatically. Self-managed (DIY) backends—`file://`, `s3://`, `gs://`, `azblob://`, and `postgres://`—have no external KMS unless you explicitly configure one, so they default to passphrase-based envelope encryption.

In interactive terminals, Pulumi prompts you to enter a passphrase when initializing a stack. In scripts, CI pipelines, and automated labs, supply the passphrase via environment variables instead:

```bash
# Point the CLI at a local directory backend without touching ~/.pulumi/credentials.json
export PULUMI_BACKEND_URL="file:///tmp/pulumi-state"

# Supply the passphrase non-interactively
export PULUMI_CONFIG_PASSPHRASE="correct-horse-battery-staple"
```

> [!WARNING]
> Never commit `PULUMI_CONFIG_PASSPHRASE` to source control. In CI, inject it from your runner's secret store, or use `PULUMI_CONFIG_PASSPHRASE_FILE` to read from a mounted secret file, or switch to a cloud KMS secrets provider.

## Project layout and `Pulumi.yaml` with `uv`

A Pulumi project is any directory containing a `Pulumi.yaml` manifest. Configuring `toolchain: uv` tells the CLI to resolve dependencies, manage `.venv`, and invoke Python through `uv` automatically.

```text
first-steps/
├── Pulumi.yaml               # Project name, runtime, and uv toolchain options
├── Pulumi.dev.yaml           # Stack-specific config and encryption salt
├── pyproject.toml            # Python package metadata and Pulumi dependencies
├── uv.lock                   # Locked dependency graph
└── __main__.py               # Infrastructure program entrypoint
```

Create `Pulumi.yaml` with explicit `uv` toolchain settings:

```yaml
name: first-steps
description: Local Pulumi lifecycle lab using pulumi_random
runtime:
  name: python
  options:
    toolchain: uv
    virtualenv: .venv
```

Pair it with a minimal `pyproject.toml`:

```toml
[project]
name = "first-steps"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "pulumi>=3.140.0,<4.0.0",
    "pulumi-random>=4.16.0,<5.0.0",
]
```

> [!IMPORTANT]
> When `toolchain: uv` is set in `Pulumi.yaml`, running `pulumi preview` or `pulumi up` automatically executes `uv sync` if `.venv` is missing or out of date with `pyproject.toml`.

## The reconciliation loop: `preview`, `up`, `refresh`, `destroy`

Pulumi reconciles three independent representations of your infrastructure:

1. **Desired state**: the resource graph emitted by running `__main__.py`.
2. **Last-known state**: the JSON checkpoint stored in your backend for the active stack.
3. **Actual live state**: the real attributes returned by each provider's `Read` RPC.

Each lifecycle command operates on a specific slice of these three representations:

- **`pulumi preview`**: Runs `__main__.py` to build the desired-state DAG, compares each resource against the last-known checkpoint using provider `Diff` RPCs, and prints the planned operations (`+ create`, `~ update`, `+- replace`, `- delete`). Nothing is written to the cloud or to state.
- **`pulumi up`**: Runs the same planning phase, asks for confirmation (unless `--yes` is passed), and executes mutations in topological order. After every individual resource operation completes, the engine writes an updated checkpoint to the backend so partial failures leave an accurate record of what exists.
- **`pulumi refresh`**: Queries every resource's provider `Read` RPC against the live environment and updates the checkpoint to match reality. Use this after manual console edits or out-of-band changes so the next `preview` diffs against true live state rather than a stale checkpoint.
- **`pulumi destroy`**: Walks the dependency graph in reverse topological order, deleting every resource recorded in the checkpoint and clearing the resource list from state. Run `pulumi stack rm <stack>` afterward if you also want to remove the empty stack and its history.

## Replacement vs. in-place update semantics

When a resource's inputs change between deployments, the provider's `Diff` RPC decides whether the change can be applied **in-place** (`~ update`) or requires **replacement** (`+- replace` or `-+ replace`).

- **In-place update (`~`)**: Mutable attributes—such as tags, descriptions, or scaling counts—are patched via the provider's `Update` RPC. The physical resource ID and downstream references remain intact.
- **Replacement (`+-` or `-+`)**: Immutable attributes—such as an AWS VPC CIDR block, a database engine version, or a `RandomString`'s `length` or `keepers`—cannot be modified on an existing object. The provider forces a new resource to be created and the old one deleted.

### Controlling replacement order with `create_before_delete`

By default, Pulumi uses **create-before-delete** (`+-`) for auto-named resources: it provisions the new resource, updates any downstream dependents to point at the new resource's outputs, and only then deletes the old resource. This avoids downtime for stateless compute, load-balanced targets, and generated credentials.

If a resource has an explicit physical `name` (disabling auto-naming) or occupies a singleton slot where two instances cannot coexist, creating the replacement first causes a name collision error. For those cases, Pulumi defaults to **delete-before-replace** (`-+`), or you can control it explicitly via `ResourceOptions`:

```python
import pulumi
import pulumi_random as random

# Default behavior on auto-named resources: create replacement before deleting old
pet = random.RandomPet(
    "service-pet",
    length=2,
    opts=pulumi.ResourceOptions(
        delete_before_replace=False,  # Explicit create-before-delete
    ),
)

# Force delete-before-replace when physical uniqueness prevents overlap
singleton_id = random.RandomId(
    "singleton-id",
    byte_length=8,
    opts=pulumi.ResourceOptions(
        delete_before_replace=True,
    ),
)
```

> [!CAUTION]
> Setting `delete_before_replace=True` introduces a brief window where the resource does not exist during replacement. Conversely, `delete_before_replace=False` (`create_before_delete`) fails if you hardcode a globally unique physical `name` property on the resource.

## Hands-on local lab: `pulumi_random` lifecycle

This lab runs completely locally using the `file://` backend and `pulumi_random`—no cloud account or API keys required.

### 1. Create the project directory and files

```bash
mkdir -p /tmp/pulumi-lab-01 && cd /tmp/pulumi-lab-01
mkdir -p /tmp/pulumi-lab-state
```

Write `Pulumi.yaml`:

```yaml
name: first-steps
description: Local Pulumi lifecycle lab using pulumi_random
runtime:
  name: python
  options:
    toolchain: uv
    virtualenv: .venv
```

Write `pyproject.toml`:

```toml
[project]
name = "first-steps"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "pulumi>=3.140.0,<4.0.0",
    "pulumi-random>=4.16.0,<5.0.0",
]
```

Write `__main__.py`:

```python
import pulumi
import pulumi_random as random

# Auto-named random pet name; changes to `length` or `keepers` trigger replacement
app_pet = random.RandomPet(
    "app-pet",
    length=2,
    separator="-",
    keepers={"generation": "v1"},
)

# Random password tied to the pet name; secretness is automatically preserved
db_password = random.RandomPassword(
    "db-password",
    length=20,
    special=True,
    override_special="!@#%&*",
    keepers={"pet": app_pet.id},
)

# Random string with explicit create-before-delete semantics
session_salt = random.RandomString(
    "session-salt",
    length=16,
    special=False,
    opts=pulumi.ResourceOptions(
        delete_before_replace=False,
    ),
)

pulumi.export("pet_name", app_pet.id)
pulumi.export("session_salt", session_salt.result)
pulumi.export("db_password", db_password.result)
```

### 2. Initialize the backend, stack, and dependencies

```bash
export PULUMI_BACKEND_URL="file:///tmp/pulumi-lab-state"
export PULUMI_CONFIG_PASSPHRASE="local-lab-passphrase"

uv sync
pulumi stack init dev
```

### 3. Preview and deploy

```bash
pulumi preview
pulumi up --yes
```

Inspect the stack outputs—notice `db_password` is masked as `[secret]` by default because `RandomPassword.result` is marked secret in the provider schema:

```bash
pulumi stack output
pulumi stack output db_password --show-secrets
```

### 4. Observe replacement semantics

Edit `keepers={"generation": "v1"}` to `keepers={"generation": "v2"}` in `__main__.py` and run `pulumi preview`. Because `app_pet.id` feeds `db_password`'s `keepers`, the engine plans a cascading `+- replace` on both `app-pet` and `db-password`, while leaving `session-salt` untouched:

```bash
sed -i 's/"generation": "v1"/"generation": "v2"/' __main__.py
pulumi preview
pulumi up --yes
```

### 5. Refresh and destroy

Run `pulumi refresh` to verify live state matches the checkpoint, then tear down the stack and clean up the temporary directories:

```bash
pulumi refresh --yes
pulumi destroy --yes
pulumi stack rm dev --yes
```

Continue to [Projects, Stacks and State](02-projects-and-stacks.md) to see how multiple projects and stacks coordinate state and share outputs across boundaries.
