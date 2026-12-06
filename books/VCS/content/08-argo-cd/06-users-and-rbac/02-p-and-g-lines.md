---
title: The p Line and the g Line
---

# The p Line and the g Line

Argo CD enforces RBAC using [Casbin](https://casbin.org/) policies stored in the `argocd-rbac-cm` ConfigMap (global scope) or inside an `AppProject` resource (project scope). Every policy rule is either a `p` line (permission) or a `g` line (group or role assignment).

## Anatomy of a `p` Line

A `p` line defines what a subject (a user or a role) can do to a resource within an object path:

```csv
p, <subject>, <resource>, <action>, <object>, <effect>
```

Each field has a strict syntax:

| Field | Purpose | Examples |
| :--- | :--- | :--- |
| `<subject>` | Role name (`role:...`) or local username | `role:deployer`, `ci-deployer` |
| `<resource>` | Argo CD resource type | `applications`, `applicationsets`, `clusters`, `repositories`, `projects`, `accounts`, `certificates`, `gpgkeys`, `logs`, `exec` |
| `<action>` | Operation on the resource | `get`, `create`, `update`, `delete`, `sync`, `override`, `action/*` |
| `<object>` | Scoped target pattern | `<project>/<app>`, `<project>/*`, `*/*`, or `<cluster-url>` |
| `<effect>` | Decision when matched | `allow` or `deny` |

> [!NOTE]
> The `logs` and `exec` resources are separate from `applications`. Granting `applications, get, */*, allow` lets a user view application status in the UI, but they cannot read pod logs or open a container shell unless explicitly granted `logs, get` and `exec, create`.

### Built-in Roles

Argo CD ships with two pre-defined roles that you reference in `g` lines or `policy.default`:

- `role:readonly`: Grants `get` on all resources (`applications`, `projects`, `clusters`, `repositories`, `certificates`, `accounts`, `gpgkeys`).
- `role:admin`: Grants `*` (all actions) on `*/*` (all resources in all projects).

### Object Patterns for Applications

Application objects always take the form `<project>/<application>`. If an Application `payments-api` belongs to project `fintech`, its object string is `fintech/payments-api`. Using `*/payments-api` matches across projects, while `fintech/*` matches every application in the `fintech` project.

For cluster-level resources (`clusters`, `repositories`, `projects`, `accounts`), the object is the resource identifier (such as `https://kubernetes.default.svc` for a cluster, or the repository URL, or `*`).

## Anatomy of a `g` Line

A `g` line binds a user or an external OIDC/Dex group to a role:

```csv
g, <user-or-external-group>, <role>
```

Examples:

```csv
# Bind a local account to a custom role
g, alice, role:fintech-deployer

# Bind an OIDC/GitHub group claim to built-in admin
g, platform-engineering:sre, role:admin

# Role inheritance: fintech-lead inherits everything in fintech-deployer
g, role:fintech-lead, role:fintech-deployer
```

## Complete `argocd-rbac-cm` Example

A production `argocd-rbac-cm` ConfigMap combines `policy.default` (fallback for authenticated users with no explicit binding), `scopes` (which JWT claims Argo CD inspects for group membership), and `policy.csv`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: argocd-rbac-cm
  namespace: argocd
  labels:
    app.kubernetes.io/name: argocd-rbac-cm
    app.kubernetes.io/part-of: argocd
data:
  # Default role for authenticated users with no matching p/g lines.
  # Set to "" (empty) for zero-trust least privilege.
  policy.default: role:readonly

  # JWT claims used to match g lines (default is "[groups]")
  scopes: "[groups, email]"

  policy.csv: |
    # CI deployer: can view and sync apps in the "web" project, nothing else
    p, role:web-ci, applications, get, web/*, allow
    p, role:web-ci, applications, sync, web/*, allow
    g, ci-deployer, role:web-ci

    # Application developers: full app lifecycle in "web", plus pod logs, but no exec or cluster changes
    p, role:web-dev, applications, *, web/*, allow
    p, role:web-dev, logs, get, web/*, allow
    p, role:web-dev, exec, create, web/*, deny
    p, role:web-dev, projects, get, web, allow
    g, github:web-team, role:web-dev

    # Platform admins
    g, github:platform-sre, role:admin
```

> [!WARNING]
> Always quote or explicitly restrict `policy.default`. Leaving `policy.default: role:admin` in a lab ConfigMap and promoting it to production gives every authenticated SSO user full cluster-admin control over every Argo CD project.

## Deny Precedence and Evaluation Order

Argo CD uses Casbin's `deny-override` matcher for `policy.csv`:

1. If **any** matching `p` line evaluates to `deny`, the request is denied—even if another `p` line or `role:admin` grants `allow`.
2. If no `deny` matches and at least one `allow` matches, the request is allowed.
3. If neither matches, Argo CD falls back to `policy.default`.

This makes explicit `deny` rules effective guardrails, such as blocking `delete` on production applications for a team that otherwise has `*` permissions in a project.

## Project-Scoped Roles (`AppProject`)

When many teams share one Argo CD instance, putting every team's rules in `argocd-rbac-cm` creates a central bottleneck. Instead, define project-local roles inside the `AppProject` manifest under `spec.roles`. Project roles automatically use the subject format `proj:<project-name>:<role-name>` and can only reference resources inside that project:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: fintech
  namespace: argocd
spec:
  sourceRepos:
    - https://github.com/acme/fintech-manifests.git
  destinations:
    - namespace: "fintech-*"
      server: https://kubernetes.default.svc
  roles:
    - name: ci-deployer
      description: Sync fintech apps from CI
      policies:
        - p, proj:fintech:ci-deployer, applications, get, fintech/*, allow
        - p, proj:fintech:ci-deployer, applications, sync, fintech/*, allow
      groups:
        - github:fintech-ci
      jwtTokens:
        - iat: 1736928000
```

Project roles also support project-scoped JWT tokens (`argocd proj role create-token`), which are stored on the `AppProject` status/spec rather than in `argocd-secret`.

## Failure Modes

- **6-field vs 5-field typo:** Omitting `<effect>` (`allow` or `deny`) or adding an extra comma causes the Argo CD API server to log a Casbin parse error and ignore the malformed policy or fail validation.
- **Wrong `scopes` claim:** If your OIDC provider sends groups in `cognito:groups` or `roles` instead of `groups`, `g` lines never match until `scopes: "[roles]"` is configured in `argocd-rbac-cm`.
- **Project sandbox rejection:** Even with `role:admin` in `argocd-rbac-cm`, an Application sync fails if its `repoURL` or destination cluster/namespace is not permitted by the `AppProject` `sourceRepos` and `destinations` allowlists. RBAC controls *who* can act; `AppProject` controls *where* an app can pull from and deploy to.
