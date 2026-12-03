---
title: 'Pulumi ESC: environments, secrets, and dynamic credentials'
---

# Pulumi ESC: environments, secrets, and dynamic credentials

![Pulumi ESC composition showing base defaults, dynamic OIDC credentials, and external secret stores merging into an environment consumed by stacks and CLI commands.](../../images/diagram-pulumi-esc-composition.svg)

Static configuration files do not scale cleanly across dozens of stacks and CI pipelines. Copying `aws:region`, database hosts, and long-lived IAM keys into every `Pulumi.<stack>.yaml` creates drift, multiplies secret rotation work, and leaves static credentials sitting on developer laptops.

**Pulumi ESC** (Environments, Secrets, and Configuration) centralizes configuration into composable, hierarchical YAML documents. Instead of storing static credentials, an ESC environment mints short-lived cloud tokens on demand via OpenID Connect (OIDC), fetches secrets from external vaults at evaluation time, and projects the resolved values into Pulumi stacks, shell environment variables, and temporary files.

## Anatomy of an ESC Environment

An ESC environment is a YAML document stored in Pulumi Cloud (under `<org>/<project>/<env-name>` or `<org>/<env-name>`) with two top-level keys: `imports` and `values`.

```yaml
imports:
  - shared/base-defaults
  - shared/aws-oidc-dev

values:
  appPort: 8080
  database:
    host: postgres.dev.internal
    password:
      fn::secret: "replace-with-provider-lookup"

  pulumiConfig:
    aws:region: ${aws.region}
    app:port: ${appPort}
    app:dbPassword: ${database.password}

  environmentVariables:
    AWS_ACCESS_KEY_ID: ${aws.login.accessKeyId}
    AWS_SECRET_ACCESS_KEY: ${aws.login.secretAccessKey}
    AWS_SESSION_TOKEN: ${aws.login.sessionToken}
    APP_PORT: ${appPort}

  files:
    APP_TLS_CA: ${tls.caCert}
```

### Reserved Output Keys

ESC evaluates the entire `values` tree, resolving functions and `${...}` interpolations, and treats three keys as special projections:

| Key | Consumer | Behavior |
| :--- | :--- | :--- |
| **`pulumiConfig`** | `pulumi preview` / `pulumi up` | Automatically merged into stack configuration as if set in `Pulumi.<stack>.yaml` |
| **`environmentVariables`** | `esc run` and `pulumi` CLI | Exported as process environment variables for the command's lifetime |
| **`files`** | `esc run` | Written to temporary files on disk; the key name becomes an env var holding the file path |

> [!IMPORTANT]
> Values placed outside `pulumiConfig`, `environmentVariables`, and `files` act as intermediate variables. They are visible when inspecting the resolved environment, but they are not injected into stacks or child processes unless referenced by one of the three projection keys.

## Composition and Merge Semantics

Listing environments under `imports` builds a layered configuration tree. Imported environments are evaluated in order and deep-merged from top to bottom, with the current file's `values` taking highest precedence.

```text
shared/base-defaults      (region = us-east-1, logLevel = info)
        │
        ▼  deep-merge
shared/aws-oidc-dev       (aws.login = OIDC STS creds)
        │
        ▼  deep-merge
apps/payments-dev         (logLevel = debug, app:port = 8080)
```

For example, if `shared/base-defaults` sets `logLevel: info` and `apps/payments-dev` sets `logLevel: debug`, the resolved environment yields `debug`. Maps are merged recursively by key; lists and scalar values are replaced by later definitions.

> [!TIP]
> Keep OIDC login providers in dedicated environments (such as `auth/aws-dev` and `auth/aws-prod`) and import them into application environments. That way, developers can reuse the same application config structure while swapping only the authentication layer.

## Dynamic OIDC Credentials

ESC eliminates static cloud keys by performing an OIDC token exchange between Pulumi Cloud and your cloud provider's STS/IAM service. Every time an environment is opened, ESC requests a fresh, short-lived credential scoped to the configured role.

### AWS (`fn::open::aws-login`)

```yaml
values:
  aws:
    login:
      fn::open::aws-login:
        oidc:
          roleArn: arn:aws:iam::123456789012:role/pulumi-esc-dev
          sessionName: esc-dev-session
          duration: 1h
  environmentVariables:
    AWS_ACCESS_KEY_ID: ${aws.login.accessKeyId}
    AWS_SECRET_ACCESS_KEY: ${aws.login.secretAccessKey}
    AWS_SESSION_TOKEN: ${aws.login.sessionToken}
```

### GCP (`fn::open::gcp-login`)

```yaml
values:
  gcp:
    login:
      fn::open::gcp-login:
        project: 123456789012
        oidc:
          workloadPoolId: pulumi-pool
          providerId: pulumi-oidc
          serviceAccount: pulumi-deployer@my-project.iam.gserviceaccount.com
  environmentVariables:
    GOOGLE_OAUTH_ACCESS_TOKEN: ${gcp.login.accessToken}
```

### Azure (`fn::open::azure-login`)

```yaml
values:
  azure:
    login:
      fn::open::azure-login:
        oidc:
          tenantId: 00000000-0000-0000-0000-000000000000
          subscriptionId: 11111111-1111-1111-1111-111111111111
          clientId: 22222222-2222-2222-2222-222222222222
  environmentVariables:
    ARM_CLIENT_ID: ${azure.login.clientId}
    ARM_OIDC_TOKEN: ${azure.login.oidc.token}
    ARM_SUBSCRIPTION_ID: ${azure.login.subscriptionId}
    ARM_TENANT_ID: ${azure.login.tenantId}
    ARM_USE_OIDC: "true"
```

Because credentials live only for the `duration` window and are never written to `Pulumi.<stack>.yaml`, a leaked repo or workstation backup contains zero long-lived cloud keys.

## External Secret Providers

When secrets already live in an organization's vault, ESC pulls them dynamically during evaluation instead of duplicating them.

### AWS Secrets Manager (`fn::open::aws-secrets`)

Chain `aws-secrets` after `aws-login` so ESC authenticates to AWS with the temporary OIDC session and reads the secret in the same evaluation pass:

```yaml
values:
  aws:
    login:
      fn::open::aws-login:
        oidc:
          roleArn: arn:aws:iam::123456789012:role/pulumi-esc-dev
          sessionName: esc-secrets-reader
    secrets:
      fn::open::aws-secrets:
        region: us-west-2
        login: ${aws.login}
        get:
          dbCreds:
            secretId: /dev/payments/postgres
  pulumiConfig:
    payments:dbPassword: ${aws.secrets.dbCreds.password}
```

### HashiCorp Vault (`fn::open::vault-secrets`)

```yaml
values:
  vault:
    secrets:
      fn::open::vault-secrets:
        address: https://vault.internal.example.net:8200
        jwt:
          role: pulumi-esc-reader
          mount: jwt
        read:
          apiKey:
            path: secret/data/payments/stripe
  pulumiConfig:
    payments:stripeKey: ${vault.secrets.apiKey.data.key}
```

### 1Password (`fn::open::1password-secrets`)

```yaml
values:
  op:
    secrets:
      fn::open::1password-secrets:
        serviceAccountToken:
          fn::secret:
            ciphertext: ZXNje...
        get:
          npmToken:
            reference: op://Engineering/npm-publish/token
  environmentVariables:
    NPM_TOKEN: ${op.secrets.npmToken}
```

> [!WARNING]
> Always wrap static bootstrap tokens (such as a 1Password service account token) in `fn::secret` so ESC encrypts them at rest. Never commit plaintext tokens into ESC YAML definitions.

## Evaluating Environments with the `esc` CLI

The standalone `esc` CLI lets you inspect, validate, and inject environments into any local command—not just Pulumi.

```bash
# Open and display the resolved environment (secrets are masked by default)
esc env open my-org/payments/dev

# Reveal secret values as JSON for debugging or piping to jq
esc env open my-org/payments/dev --show-secrets --format json

# Inject environmentVariables and files into any subprocess
esc run my-org/payments/dev -- aws sts get-caller-identity
esc run my-org/payments/dev -- pytest tests/integration/
```

When `esc run` exits, any temporary files created via `files:` are deleted from disk automatically, and the injected `environmentVariables` disappear with the child process.

## Binding ESC Environments to Pulumi Stacks

To connect an ESC environment to a Pulumi stack, list it under `environment:` in `Pulumi.<stack>.yaml`:

```yaml
encryptionsalt: v1:...
environment:
  - shared/base-defaults
  - payments/dev
config:
  payments:replicas: "2"
```

You can also manage the binding from the CLI:

```bash
pulumi config env add payments/dev --stack dev
pulumi config env ls --stack dev
```

When `pulumi preview` or `pulumi up` runs, Pulumi opens the listed ESC environments in order, merges `pulumiConfig` with the stack's local `config:` block (local `Pulumi.<stack>.yaml` keys override ESC keys), and injects `environmentVariables` into the provider plugins.

## Local and Reproducible ESC Composition Workflow

You can test ESC YAML syntax, inheritance, and `esc run` projection without provisioning cloud resources by composing two local environments in your Pulumi Cloud organization (or validating definitions with `esc env diff` and `esc env set`).

```bash
# 1. Create a base environment with shared defaults
esc env init my-org/lab-base
esc env set my-org/lab-base appName "orders-api"
esc env set my-org/lab-base logLevel "info"
esc env set my-org/lab-base pulumiConfig.app:name '${appName}'
esc env set my-org/lab-base environmentVariables.LOG_LEVEL '${logLevel}'

# 2. Create a child environment that imports base and overrides logLevel
esc env init my-org/lab-dev
cat <<'EOF' | esc env set-file my-org/lab-dev -
imports:
  - my-org/lab-base
values:
  logLevel: debug
  apiToken:
    fn::secret: dev-only-local-token
  environmentVariables:
    API_TOKEN: ${apiToken}
  files:
    APP_CONFIG_JSON: '{"featureFlag": true}'
EOF

# 3. Verify merged output (secrets masked)
esc env open my-org/lab-dev

# 4. Run a command that reads both env vars and the temporary file
esc run my-org/lab-dev -- bash -c 'echo "LOG=$LOG_LEVEL FILE=$APP_CONFIG_JSON"; cat "$APP_CONFIG_JSON"'
```

After `esc run` completes, inspect `$APP_CONFIG_JSON` from your outer shell—it is unset and the temporary file is gone. To clean up the lab environments, run `esc env rm my-org/lab-dev` and `esc env rm my-org/lab-base`.

## Related Chapters

- [Configuration and Secrets](../01-foundations/03-configuration-and-secrets.md)
- [Automation API: drive pulumi up from Python](01-automation-api.md)
- [CI/CD Pipelines, OIDC, and Pulumi Deployments](05-cicd-and-pulumi-deployments.md)
