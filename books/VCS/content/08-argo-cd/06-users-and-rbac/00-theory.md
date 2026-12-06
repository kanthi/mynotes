---
title: Theory
---

# Theory: Local Users are Passwords; RBAC is Casbin Strings

Argo CD strictly separates **authentication** (verifying identity) from **authorization** (deciding which actions an identity may perform). These two concerns live in different Kubernetes ConfigMaps and Secrets, and neither automatically implies the other: creating a user in Argo CD grants zero permissions unless a matching RBAC rule—or `policy.default`—allows access.

## Two ConfigMaps, One Secret

Argo CD stores identity and permission configuration across three core objects in the `argocd` namespace:

| Object | Responsibility | Key Fields |
| :--- | :--- | :--- |
| `argocd-cm` (ConfigMap) | Declares local user accounts and SSO/OIDC providers | `accounts.<name>: apiKey, login`, `oidc.config`, `dex.config` |
| `argocd-secret` (Secret) | Stores bcrypt password hashes and token signing keys | `accounts.<name>.password`, `accounts.<name>.tokens`, `server.secretkey` |
| `argocd-rbac-cm` (ConfigMap) | Defines Casbin RBAC policies and default role | `policy.csv`, `policy.default`, `scopes` |

```text
Request (JWT / API Key)
   │
   ▼
Authentication (argocd-cm + argocd-secret / OIDC)
   │  Produces subject (e.g. "ci-bot") + groups (e.g. "platform-eng")
   ▼
Authorization (argocd-rbac-cm Casbin engine)
   │  Evaluates p-lines and g-lines against (subject, resource, action, object)
   ▼
Allow / Deny (403 Forbidden)
```

## Authentication: Local Users vs. SSO

### Local Accounts (`argocd-cm` + `argocd-secret`)

A local user is declared in `argocd-cm` with capabilities:

- **`login`**: Allows interactive sign-in to the UI and `argocd login` CLI using a username and bcrypt-hashed password stored in `argocd-secret`.
- **`apiKey`**: Allows generating long-lived or expiring JWT bearer tokens (`argocd account generate-token`) for CI/CD pipelines and automation.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-cm
  namespace: argocd
data:
  accounts.ci-deployer: apiKey
  accounts.ci-deployer.enabled: "true"
  accounts.admin.enabled: "false" # Recommended once SSO is configured
```

> [!IMPORTANT]
> Local accounts do **not** have an RBAC role attached to their `argocd-cm` entry. Creating `accounts.ci-deployer: apiKey` only allows Argo CD to authenticate the token; without an explicit `p` or `g` rule in `argocd-rbac-cm`, every API call made with that token will fail with `PermissionDenied` (unless `policy.default` is non-empty).

### Production Best Practice: SSO for Humans, `apiKey` for Machines

In production 2025–2026 deployments:

1. **Human operators** authenticate via OIDC (directly via `oidc.config` or via the bundled Dex connector) backed by an identity provider (Okta, GitHub, Microsoft Entra ID, Keycloak). Group memberships flow into Argo CD via JWT claims (`scopes: "[groups]"`).
2. **CI/CD pipelines** authenticate with dedicated local `apiKey`-only accounts (no `login` capability, no password) or short-lived OIDC workload identity tokens.
3. **The built-in `admin` account** is disabled (`accounts.admin.enabled: "false"`) after initial bootstrap and SSO verification, or its password is rotated and vaulted strictly for break-glass recovery.

## Authorization: Casbin Policy Strings (`argocd-rbac-cm`)

Argo CD embeds the **Casbin** authorization library. Policies are plain-text CSV lines stored in `argocd-rbac-cm` under `data.policy.csv`.

Every rule is either a **policy (`p`)** line or a **grouping (`g`)** line:

- **`p` line (Permission):** `p, <subject-or-role>, <resource>, <action>, <object>, <effect>`
  - Example: `p, role:deployer, applications, sync, payments/*, allow`
- **`g` line (Group/User-to-Role Binding):** `g, <user-or-idp-group>, <role>`
  - Example: `g, ci-deployer, role:deployer`
  - Example: `g, github-org:payments-team, role:deployer`

Argo CD ships with two built-in roles:

- **`role:readonly`**: Read-only (`get`) access to all resources (`applications`, `clusters`, `projects`, `repositories`, `certificates`, `accounts`, `gpgkeys`).
- **`role:admin`**: Unrestricted (`*`) access across all resources and actions.

### The `policy.default` Setting

When a request does not match any explicit `p` line for the user's roles, Argo CD falls back to `policy.default` in `argocd-rbac-cm`:

- **Default in a fresh install:** `""` (empty string), which denies everything unless explicitly granted.
- **Common internal-platform setting:** `role:readonly`, which lets any authenticated developer view applications and logs while requiring explicit grants to sync, create, or delete.

> [!CAUTION]
> Never set `policy.default: role:admin`. Even in a small lab, doing so grants every authenticated user—and any newly created `apiKey` account—full cluster-wide control over all Argo CD projects and repositories.

## Two-Layer Enforcement: Global RBAC vs. `AppProject`

Argo CD enforces authorization at **two** boundaries:

1. **Global Casbin RBAC (`argocd-rbac-cm`):** Answers *"Can user X call `sync` or `delete` on Application `payments/api`?"*
2. **`AppProject` Policy (`spec.destinations`, `spec.sourceRepos`, `spec.roles`):** Answers *"Is Application `payments/api` allowed to deploy to cluster `prod-us` and namespace `payments` from repo `https://github.com/acme/payments`?"*

Even if a developer holds `role:admin` on a specific `AppProject`, they cannot use that `Application` to deploy into `kube-system` unless the `AppProject`'s `spec.destinations` explicitly permits `kube-system`. Both layers work together to enforce least privilege in multi-tenant clusters.

## Additional Resources

- [Creating a User](01-creating-a-user.md)
- [Policy and Grouping Lines](02-p-and-g-lines.md)
- [Verifying Grants](03-verifying-grants.md)
- [Applications and Projects](../01-concepts-and-architecture/05-applications-and-projects.md)
