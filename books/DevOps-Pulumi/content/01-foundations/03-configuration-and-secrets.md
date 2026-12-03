---
title: Configuration and Secrets
---

# Configuration and Secrets

Parameterized stacks rely on external configuration to vary behavior across `dev`, `staging`, and `prod` without duplicating code. Pulumi pairs per-stack YAML configuration with envelope encryption and runtime secret taint tracking so sensitive values never leak into logs or plaintext state files.

![Pulumi secrets lifecycle showing plaintext encryption into stack config, in-memory decryption, Output.secret tainting, and ciphertext persistence.](../../images/diagram-pulumi-secrets-flow.svg)

## `pulumi.Config` namespaces

Configuration keys in `Pulumi.<stack>.yaml` are always scoped to a namespace using `<namespace>:<key>` syntax.

- **Default project namespace**: Calling `pulumi.Config()` with no arguments resolves keys prefixed with the project's `name` from `Pulumi.yaml` (for example, `my-app:replicas`).
- **Explicit namespace**: Calling `pulumi.Config("aws")` or `pulumi.Config("network")` resolves keys under that namespace (`aws:region`, `network:cidrBlock`), allowing provider plugins and shared libraries to read their own configuration cleanly.

Set, inspect, and remove configuration values with `pulumi config`:

```bash
# Default project namespace
pulumi config set environment dev
pulumi config set replicas 3

# Explicit provider or module namespace
pulumi config set aws:region us-west-2

# Nested structured objects using --path
pulumi config set --path 'database.port' 5432
pulumi config set --path 'database.ha' true

# Encrypt a secret in the active stack config
pulumi config set --secret api_token "s3cr3t-v4lu3"
```

Those commands write `Pulumi.dev.yaml` in the project directory:

```yaml
encryptionsalt: v1:9vK8zX3...:v1:aBcDeFg...
config:
  my-app:api_token:
    secure: v1:7xPqR2...:mN9oP0qR...
  my-app:database:
    ha: true
    port: 5432
  my-app:environment: dev
  my-app:replicas: "3"
  aws:region: us-west-2
```

## Typed getters and fail-fast validation

`pulumi.Config` provides both optional (`get_*`) and required (`require_*`) typed getters. Prefer `require_*` for mandatory settings so missing or malformed keys fail immediately during program startup before any provider RPCs execute.

| Plaintext getter | Secret getter | Return type | Behavior when missing |
| :--- | :--- | :--- | :--- |
| `get(key)` | `get_secret(key)` | `str \| None` / `Output[str] \| None` | Returns `None` |
| `require(key)` | `require_secret(key)` | `str` / `Output[str]` | Raises `ConfigMissingError` |
| `get_int(key)` | `get_secret_int(key)` | `int \| None` / `Output[int] \| None` | Returns `None` |
| `require_int(key)` | `require_secret_int(key)` | `int` / `Output[int]` | Raises `ConfigMissingError` |
| `get_bool(key)` | `get_secret_bool(key)` | `bool \| None` / `Output[bool] \| None` | Returns `None` |
| `require_bool(key)` | `require_secret_bool(key)` | `bool` / `Output[bool]` | Raises `ConfigMissingError` |
| `get_float(key)` | `get_secret_float(key)` | `float \| None` / `Output[float] \| None` | Returns `None` |
| `require_float(key)` | `require_secret_float(key)` | `float` / `Output[float]` | Raises `ConfigMissingError` |
| `get_object(key)` | `get_secret_object(key)` | `Any \| None` / `Output[Any] \| None` | Returns `None` |
| `require_object(key)` | `require_secret_object(key)` | `Any` / `Output[Any]` | Raises `ConfigMissingError` |

```python
import pulumi

cfg = pulumi.Config()

# Plaintext typed configuration
env = cfg.require("environment")
replicas = cfg.get_int("replicas") or 1
enable_metrics = cfg.require_bool("enable_metrics")
db_cfg = cfg.require_object("database")  # Parses YAML/JSON dict into Python dict

# Secret getter guarantees Output[str] is tainted even if stored as plaintext in YAML
api_token = cfg.require_secret("api_token")
```

> [!TIP]
> Always read sensitive config keys with `require_secret` or `get_secret` rather than `require`. Even if an operator accidentally writes a plaintext value into `Pulumi.<stack>.yaml`, `require_secret` still wraps it in a secret `Output` at runtime so it cannot leak into state or logs.

## `Pulumi.yaml` vs. `Pulumi.<stack>.yaml` precedence

Configuration can be declared in two places:

1. **`Pulumi.yaml` (`config:` block)**: Project-wide defaults and type schemas shared across every stack.
2. **`Pulumi.<stack>.yaml` (`config:` block)**: Stack-specific overrides, `encryptionsalt`, and `secretsprovider` settings.

When both files define the same key, **`Pulumi.<stack>.yaml` takes precedence** over `Pulumi.yaml`. Because secrets in `Pulumi.<stack>.yaml` are stored as ciphertext (`secure: v1:...`), stack configuration files are safe to commit to Git alongside `Pulumi.yaml`.

```yaml
# Pulumi.yaml — project-level defaults
name: my-app
runtime:
  name: python
  options:
    toolchain: uv
config:
  replicas:
    type: integer
    default: 2
```

## Envelope encryption and secrets providers

Pulumi uses **envelope encryption** per stack: each stack maintains its own data encryption key (or PBKDF2-derived key), and a configured **secrets provider** protects that key. Changing a stack's secrets provider does not require rewriting your Python code.

| Secrets provider | CLI `--secrets-provider` flag | Key management mechanism |
| :--- | :--- | :--- |
| Pulumi Cloud | `default` (on Pulumi Cloud) | Managed per-stack KMS service |
| Passphrase | `passphrase` (default on DIY backends) | PBKDF2 + AES-256-GCM using `encryptionsalt` and `PULUMI_CONFIG_PASSPHRASE` |
| AWS KMS | `awskms://alias/my-key?region=us-east-1` | IAM-authenticated AWS KMS envelope key |
| GCP Cloud KMS | `gcpkms://projects/p/locations/l/keyRings/r/cryptoKeys/k` | IAM-authenticated Cloud KMS key |
| Azure Key Vault | `azurekeyvault://vault.vault.azure.net/keys/k/v` | Azure AD / Managed Identity Key Vault |
| HashiCorp Vault | `hashivault://my-transit-key` | Vault Transit secrets engine |

Initialize a stack with a cloud KMS provider or migrate an existing stack's provider with:

```bash
# Create a stack bound to AWS KMS
pulumi stack init prod --secrets-provider="awskms://alias/pulumi-prod?region=us-east-1"

# Migrate an existing stack from passphrase to GCP KMS (re-encrypts config and state)
pulumi stack change-secrets-provider "gcpkms://projects/prod/locations/global/keyRings/infra/cryptoKeys/pulumi"
```

> [!IMPORTANT]
> For production stacks on DIY backends (`s3://`, `gs://`, `azblob://`), prefer a cloud KMS or HashiCorp Vault secrets provider over a shared passphrase so decryption permissions are governed by IAM roles and audit trails.

## Secret taint propagation and state checkpoints

Pulumi tracks secretness as a **taint bit** attached to every `pulumi.Output[T]`. Once an `Output` is marked secret, the taint propagates automatically through every downstream transformation:

- `cfg.require_secret(...)` produces a secret `Output`.
- `pulumi.Output.secret(value)` explicitly taints any value or `Output`.
- Calling `.apply(fn)`, `pulumi.Output.all(...)`, or `pulumi.Output.format(...)` on any secret `Output` **automatically taints the resulting `Output`**. You cannot accidentally strip secretness through string formatting or Python helper functions.
- `pulumi.Output.unsecret(output)` explicitly clears the taint bit—use this only when deriving genuinely non-sensitive data (such as a public key fingerprint or string length) from a secret input.

### How secrets are persisted in state

When a secret `Output` is passed as a resource input, returned as a secret provider attribute, or exported via `pulumi.export(...)`, the engine encrypts it before writing the checkpoint JSON. In `pulumi stack export`, encrypted values appear wrapped in Pulumi's sentinel envelope:

```json
{
  "4dabf18193072939515e22adb298388d": "1b47061264138c4ac30d75fd1eb44270",
  "ciphertext": "v1:uK9mLp2...:xYzAbC123..."
}
```

The sentinel key `4dabf18193072939515e22adb298388d` tells the engine during `preview`, `up`, and `refresh` that the object is an encrypted secret payload to be decrypted in memory using the stack's secrets provider—never logged or written to disk as plaintext.

## `--show-secrets` and `additional_secret_outputs`

By default, CLI commands mask every secret value as `[secret]` in terminal output:

```bash
# Masked output
pulumi config
pulumi stack output

# Reveal plaintext values when authorized
pulumi config --show-secrets
pulumi stack output connection_dsn --show-secrets
```

Some provider resources return sensitive strings—such as generated tokens, API keys, or private key material—in output properties that the upstream provider schema does not mark as secret. Force the engine to treat those attributes as secrets by listing them in `additional_secret_outputs` on `ResourceOptions`:

```python
import pulumi
import pulumi_random as random

# RandomString.result is NOT marked secret by default in the provider schema
api_key = random.RandomString(
    "service-api-key",
    length=32,
    special=False,
    opts=pulumi.ResourceOptions(
        additional_secret_outputs=["result"],
    ),
)

# `api_key.result` is now tainted: encrypted in state and masked in CLI output
pulumi.export("api_key", api_key.result)
```

> [!CAUTION]
> Always set `additional_secret_outputs` before the first `pulumi up` creates the resource. If a resource was already checkpointed with plaintext outputs, adding `additional_secret_outputs` encrypts future checkpoints, but older state backups still retain the original plaintext.

## Hands-on local lab: secrets taint and `additional_secret_outputs`

This lab demonstrates typed configuration, secret taint propagation through `.apply()` and `Output.format()`, `additional_secret_outputs`, and checkpoint encryption using a local `file://` backend.

### 1. Initialize the project and stack

```bash
export PULUMI_BACKEND_URL="file:///tmp/pulumi-secrets-state"
export PULUMI_CONFIG_PASSPHRASE="local-lab-passphrase"
mkdir -p /tmp/pulumi-secrets-state /tmp/pulumi-lab-03 && cd /tmp/pulumi-lab-03
```

Write `Pulumi.yaml`:

```yaml
name: secrets-lab
description: Local secrets taint propagation lab
runtime:
  name: python
  options:
    toolchain: uv
    virtualenv: .venv
```

Write `pyproject.toml`:

```toml
[project]
name = "secrets-lab"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "pulumi>=3.140.0,<4.0.0",
    "pulumi-random>=4.16.0,<5.0.0",
]
```

Create the stack and populate typed plaintext and encrypted configuration:

```bash
uv sync
pulumi stack init dev
pulumi config set environment dev
pulumi config set replicas 2
pulumi config set enable_tls true
pulumi config set --path 'service.port' 8443
pulumi config set --secret api_seed "super-secret-seed-99"
```

### 2. Write `__main__.py` to exercise taint propagation

```python
import pulumi
import pulumi_random as random

cfg = pulumi.Config()
env = cfg.require("environment")
replicas = cfg.require_int("replicas")
enable_tls = cfg.require_bool("enable_tls")
service_cfg = cfg.require_object("service")
api_seed = cfg.require_secret("api_seed")

# RandomString.result is plaintext by default; force secret taint via ResourceOptions
signing_key = random.RandomString(
    "signing-key",
    length=24,
    special=False,
    opts=pulumi.ResourceOptions(
        additional_secret_outputs=["result"],
    ),
)

# Combining plaintext config with a secret Output taints the entire derived Output
auth_header = pulumi.Output.format(
    "Bearer {0}:{1}:{2}",
    env,
    api_seed,
    signing_key.result,
)

# Transforming a secret Output with .apply() preserves the secret taint
key_preview = signing_key.result.apply(lambda k: f"len={len(k)} prefix={k[:4]}")

# Explicitly strip taint only for non-sensitive metadata
key_length = pulumi.Output.unsecret(signing_key.result.apply(len))

pulumi.export("environment", env)
pulumi.export("replicas", replicas)
pulumi.export("tls_port", f"{'https' if enable_tls else 'http'}://:{service_cfg['port']}")
pulumi.export("key_length", key_length)
pulumi.export("signing_key", signing_key.result)
pulumi.export("auth_header", auth_header)
pulumi.export("key_preview", key_preview)
```

### 3. Deploy and verify masking vs. checkpoint encryption

```bash
pulumi up --yes
```

Inspect stack outputs—`signing_key`, `auth_header`, and `key_preview` all display `[secret]`, while `key_length` is visible in plaintext because `Output.unsecret` cleared its taint:

```bash
pulumi stack output
pulumi stack output auth_header --show-secrets
```

Export the raw state checkpoint and verify that secret values are stored as `{ "4dabf18193072939515e22adb298388d": ... , "ciphertext": "v1:..." }` rather than plaintext:

```bash
pulumi stack export --file /tmp/secrets-lab-state.json
grep -A 3 "4dabf18193072939515e22adb298388d" /tmp/secrets-lab-state.json
```

### 4. Clean up

```bash
pulumi destroy --yes
pulumi stack rm dev --yes
```

Continue to [Inputs and Outputs](04-inputs-and-outputs.md) to explore Pulumi's asynchronous `Output[T]` DAG, `.apply()`, and `Output.all()`.
