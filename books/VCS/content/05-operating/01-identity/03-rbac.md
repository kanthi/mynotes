---
title: RBAC and Fine-Grained Permissions
---
# RBAC and Fine-Grained Permissions

Repository access control in modern engineering organizations operates across four distinct layers: organization-wide Role-Based Access Control (RBAC), repository-level roles, branch/tag protection rules, and path-level `CODEOWNERS` enforcement. Relying on coarse repository roles alone either blocks daily velocity or leaves production branches exposed to accidental or unauthorized changes.

## Standard RBAC Tiers

Most Git platforms (GitHub, GitLab, Forgejo/Gitea, Bitbucket) implement a five-tier hierarchy or close equivalents:

| Role | Code Read & Clone | Issues & PR Triage | Push Feature Branches | Push Protected / Merge | Settings, Secrets & Webhooks |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Read / Reporter** | Yes | Comment / open issues | No | No | No |
| **Triage** | Yes | Label, close, assign | No | No | No |
| **Write / Developer** | Yes | Yes | Yes | Only via approved PR | No |
| **Maintain** | Yes | Yes | Yes | Merge; manage CI/branches | Limited (no billing/delete) |
| **Admin / Owner** | Yes | Yes | Yes | Full control | Full control (secrets, delete) |

### Custom Roles and Separation of Duties

Modern enterprise tiers (GitHub Custom Repository Roles, GitLab Custom Roles) allow decomposing `Maintain` and `Admin` into narrow capabilities. For example:
- Grant a **Security Auditor** role `read` access plus `view_security_alerts` and `dismiss_alerts` without granting `write` access to code.
- Grant a **Release Manager** role `bypass_branch_protections` on `release/*` branches without granting access to repository secrets or webhook configuration.

> [!IMPORTANT]
> Never grant `Admin` or `Owner` to day-to-day engineering teams. An `Admin` can disable branch protection rules, read/exfiltrate deployment secrets via modified workflows, or force-push over `main`. Keep `Admin` restricted to a small platform team or break-glass procedure.

## Layered Defense: Protection Rules, CODEOWNERS, and Environments

RBAC defines *who* can touch a repository; protection rules and `CODEOWNERS` define *what* can change and *under what conditions*.

1. **Branch and Tag Protection (Rulesets)**:
   - Require Pull Request / Merge Request reviews (minimum 1–2 approvals).
   - Dismiss stale approvals when new commits are pushed.
   - Require status checks (CI build, unit tests, SAST) to pass on the exact merge commit.
   - Block force-pushes and branch deletion.
2. **Path-Level Ownership (`CODEOWNERS`)**:
   - Maps file globs to teams or individuals who must approve changes touching sensitive paths (infrastructure, auth middleware, billing, CI workflows).
3. **Deployment Environments**:
   - Separates *code write* from *production deploy*. Production secrets live inside an `environment: production` scope guarded by required human reviewers and restricted to `refs/heads/main` or `refs/tags/v*`.

### Example `CODEOWNERS` Policy

```text
# Default fallback owner for any unmatched file
*                               @acme/platform-triage

# Security-critical and CI/CD paths require specialized team sign-off
/.github/workflows/             @acme/platform-security @acme/release-eng
/infra/terraform/               @acme/cloud-infra
/services/auth/                 @acme/security-eng

# Documentation updates only require docs team approval
/docs/                          @acme/docs
*.md                            @acme/docs
```

### Enforcing Environment and Token Least Privilege

In CI/CD pipelines, always restrict the default workflow token to read-only and grant write scopes only to the specific job that needs them:

```yaml
# GitHub Actions: least-privilege default permissions with isolated deploy job
permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make test

  deploy-prod:
    needs: test
    if: github.ref == 'refs/heads/main'
    environment: production
    permissions:
      id-token: write
      contents: read
    steps:
      - run: ./scripts/deploy.sh
```

## Common Permission Failure Modes

- **Base Organization Permission Overreach**: Setting the organization's default base permission to `Write` instead of `None` or `Read` silently grants every new hire push access to every internal repository, bypassing least-privilege team grants.
- **Silent `CODEOWNERS` Syntax Errors**: Unresolvable team handles, private teams invisible to the repository, or invalid glob patterns cause `CODEOWNERS` rules to silently skip enforcement on some platforms. Always test `CODEOWNERS` syntax with your forge's validator or a test PR.
- **Admin Bypass Normalization**: Checking "Allow administrators to bypass branch protections" turns emergency break-glass into a routine shortcut. Use GitHub Rulesets or GitLab "Allowed to merge/push" lists to enforce rules on admins too, relying on a logged break-glass team only during incidents.
- **Unprotected CI/CD Workflow Paths**: Allowing any `Write` user to modify `.github/workflows/` or `.gitlab-ci.yml` on a feature branch—and running those modified workflows with access to shared runner caches or secrets—allows privilege escalation from `Write` to `Admin`.
