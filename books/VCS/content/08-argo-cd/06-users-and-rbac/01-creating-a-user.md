---
title: Creating a User
---

# Creating a User

Argo CD separates **authentication** (proving who you are) from **authorization** (deciding what you can touch). Local accounts are defined declaratively in the `argocd-cm` ConfigMap, while their password hashes and API tokens are stored in `argocd-secret`. Creating a user in `argocd-cm` gives them zero permissions by default until an RBAC policy grants access.

## Account Capabilities: `apiKey` and `login`

Every local account entry in `argocd-cm` follows the key pattern `accounts.<username>` and accepts a comma-separated list of capabilities:

| Capability | Purpose | Typical Use Case |
| :--- | :--- | :--- |
| `apiKey` | Allows generating bearer JWT tokens via `argocd account generate-token` | CI/CD pipelines, automation bots, Terraform providers |
| `login` | Allows interactive login via the Web UI and `argocd login` with a password | Break-glass human operators, local lab environments |

You can also disable an account without deleting its credentials by setting `accounts.<username>.enabled: "false"`. This immediately invalidates existing `apiKey` tokens and blocks `login` sessions for that account.

> [!IMPORTANT]
> In production clusters integrated with an OIDC provider (Okta, GitHub, Dex, Entra ID), disable password login on the built-in `admin` account (`accounts.admin.enabled: "false"`) once SSO and RBAC groups are verified. Keep a separate break-glass local account disabled until needed, or rotate its `argocd-secret` hash via your secret manager.

## Declarative Account Creation

Add local accounts to `argocd-cm` in the `argocd` namespace. If you manage Argo CD with GitOps (self-managed Argo CD) or Kustomize, patch `argocd-cm` directly:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cm
  namespace: argocd
  labels:
    app.kubernetes.io/name: argocd-cm
    app.kubernetes.io/part-of: argocd
data:
  # CI automation: token-only, cannot log into the Web UI
  accounts.ci-deployer: apiKey
  # Human operator: UI/CLI login plus personal API tokens
  accounts.alice: apiKey, login
  # Explicitly disabled break-glass account
  accounts.breakglass: apiKey, login
  accounts.breakglass.enabled: "false"
```

Apply the ConfigMap change:

```bash
kubectl apply -f argocd-cm.yaml
```

Verify that Argo CD recognizes the new accounts:

```bash
argocd account list
```

```text
NAME         ENABLED  CAPABILITIES
admin        true     apiKey, login
alice        true     apiKey, login
breakglass   false    apiKey, login
ci-deployer  true     apiKey
```

## Setting Passwords and Generating Tokens

Defining `accounts.alice` in `argocd-cm` does not set a password. Argo CD stores bcrypt-hashed passwords in `argocd-secret` under `accounts.<username>.password` and the password modification timestamp under `accounts.<username>.passwordMtime`.

### Interactive and Scripted Password Assignment

An administrator can set or rotate a local user's password with the `argocd` CLI:

```bash
argocd account update-password \
  --account alice \
  --current-password "$ARGOCD_ADMIN_PASSWORD" \
  --new-password "$ALICE_INITIAL_PASSWORD"
```

Under the hood, the API server hashes the new password with bcrypt, updates `argocd-secret`, and records the current UTC timestamp in `passwordMtime`. Any token issued before `passwordMtime` is rejected.

### Declarative Password Hashing (GitOps / External Secrets)

When bootstrapping clusters automatically, avoid imperative `argocd account update-password` calls. Generate a bcrypt hash offline and inject it into `argocd-secret` via SealedSecrets, External Secrets Operator, or SOPS:

```bash
htpasswd -nbBC 10 "" "your-strong-password" | tr -d ':\n' | sed 's/$2y/$2a/'
```

Store the resulting hash and an RFC 3339 timestamp in `argocd-secret`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: argocd-secret
  namespace: argocd
type: Opaque
stringData:
  accounts.alice.password: "$2a$10$..."
  accounts.alice.passwordMtime: "2026-01-15T08:00:00Z"
```

### Issuing Scoped API Tokens

For `ci-deployer`, which has only the `apiKey` capability, generate a JWT token with an explicit expiration (`--expires-in`) so leaked CI credentials cannot persist indefinitely:

```bash
argocd account generate-token --account ci-deployer --expires-in 720h
```

To revoke all tokens for `ci-deployer` immediately, rotate its `accounts.ci-deployer.tokens` entry in `argocd-secret` or delete the specific token ID listed by `argocd account get --account ci-deployer`.

## Failure Modes

- **Account missing from `argocd account list`:** The `argocd-cm` ConfigMap is in the wrong namespace, lacks the `app.kubernetes.io/part-of: argocd` label (in older installs), or contains a typo such as `account.alice` (singular) instead of `accounts.alice`.
- **Token rejected with `401 Unauthorized`:** Check whether `accounts.<name>.enabled` is `"false"`, whether `passwordMtime` in `argocd-secret` is newer than the token's `iat` claim, or whether the `apiKey` capability was removed from `argocd-cm`.
- **User logs in but sees zero applications:** Authentication succeeded, but authorization failed. New local accounts have no implicit role; proceed to [The p Line and the g Line](02-p-and-g-lines.md) to grant permissions.
