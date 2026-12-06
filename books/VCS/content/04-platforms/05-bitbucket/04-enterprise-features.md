---
title: Enterprise Features
---

# Enterprise Features

Enterprise adoption of a Git hosting platform turns on identity governance, enforced policy at merge time, horizontal read scaling, and auditable change trails. Bitbucket splits these capabilities across two distinct architectures: **Bitbucket Cloud** (multi-tenant SaaS, tiered into Standard, Premium, and Enterprise plans, governed through Atlassian Administration and Atlassian Guard) and **Bitbucket Data Center** (self-managed JVM cluster with shared NFS/SMB home storage, Hazelcast clustering, and ElasticSearch/OpenSearch). Treating them as identical leads to broken assumptions during architecture reviews and migrations.

## Identity, Access Control, and Token Governance

Enterprise authentication in Bitbucket Cloud routes through **Atlassian Guard** (formerly Atlassian Access), which binds workspace membership to an external Identity Provider (IdP) via SAML 2.0 and synchronizes group memberships via SCIM. In Bitbucket Data Center, SAML/OIDC SSO and LDAP/Crowd directory connectors run inside the JVM application nodes directly.

### Scoped Access Tokens Over User Credentials

Production automation must never rely on personal user passwords or legacy App Passwords tied to an individual's Atlassian account. When an engineer leaves and their SCIM user is deactivated, every CI pipeline or webhook integration using their personal token breaks immediately.

Bitbucket Cloud provides three non-human token scopes:

| Token Scope | Blast Radius | Primary Use Case |
| :--- | :--- | :--- |
| **Repository Access Token** | Single repository | CI push-back (tags, version bumps), repo-specific bots |
| **Project Access Token** | All repositories in one project | Cross-repo release orchestration, monorepo tooling |
| **Workspace Access Token** | Entire workspace | Org-wide compliance scanners, repo provisioning |

> [!IMPORTANT]
> Bitbucket Cloud Workspace, Project, and Repository Access Tokens require a **Premium** plan (or Enterprise). On Standard plans, teams are forced back to OAuth consumers or scoped API tokens, which complicates least-privilege automation.

In Bitbucket Data Center, **HTTP Access Tokens** can be scoped per project or repository with explicit `PROJECT_READ`, `REPO_WRITE`, or `REPO_ADMIN` permissions and mandatory expiration policies enforced cluster-wide.

### Network Perimeter and IP Allowlisting

Bitbucket Cloud Premium/Enterprise enforces IP allowlisting at the workspace boundary for both Git operations (HTTPS/SSH) and REST API calls. When enabling IP allowlisting, self-hosted Bitbucket Pipelines runners and third-party SaaS webhooks (such as Snyk or SonarCloud) must have their egress CIDRs explicitly listed, or API status callbacks will fail silently with `403 Forbidden`.

## Branch Permissions, Merge Checks, and Policy Enforcement

Repository governance relies on enforcing invariants before commits reach protected branches such as `main` or `release/*`.

### Declarative Branch Restrictions via REST API

Clicking through repository settings for hundreds of repositories causes configuration drift. Both Bitbucket Cloud and Data Center expose REST APIs to enforce branch restrictions as code. The following script provisions standard enterprise branch protections on `main` in Bitbucket Cloud using a Project or Workspace Access Token:

```bash
#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="${BB_WORKSPACE:?Set BB_WORKSPACE}"
REPO_SLUG="${BB_REPO:?Set BB_REPO}"
TOKEN="${BB_ACCESS_TOKEN:?Set BB_ACCESS_TOKEN}"
API="https://api.bitbucket.org/2.0/repositories/${WORKSPACE}/${REPO_SLUG}/branch-restrictions"

# 1. Require pull requests (block direct pushes to main)
curl -sfS -X POST "$API" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "kind": "push",
    "branch_match_kind": "glob",
    "pattern": "main",
    "users": [],
    "groups": []
  }' > /dev/null

# 2. Prevent branch deletion and force-pushes
for kind in delete force; do
  curl -sfS -X POST "$API" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{
      \"kind\": \"${kind}\",
      \"branch_match_kind\": \"glob\",
      \"pattern\": \"main\"
    }" > /dev/null
done

# 3. Require at least 2 approvals and 1 passing build
curl -sfS -X POST "$API" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "kind": "require_approvals_to_merge",
    "branch_match_kind": "glob",
    "pattern": "main",
    "value": 2
  }' > /dev/null

curl -sfS -X POST "$API" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "kind": "require_passing_builds_to_merge",
    "branch_match_kind": "glob",
    "pattern": "main",
    "value": 1
  }' > /dev/null

echo "Branch restrictions applied to ${WORKSPACE}/${REPO_SLUG}:main"
```

### Custom Merge Checks and CODEOWNERS

Built-in merge checks cover approval counts, unresolved pull request tasks, minimum passing builds, and default reviewers. Enterprise workflows often require domain-specific gates: blocking merges if a Jira ticket is not in `In Review`, rejecting PRs that touch `db/migrations/` without DBA approval, or enforcing signed commits.

- **Bitbucket Data Center** ships native **Code Owners** support (via a `CODEOWNERS` file in `.bitbucket/` or repo root) alongside Java/OSGi **Merge Check** plugins and ScriptRunner hooks.
- **Bitbucket Cloud** implements custom merge checks through **Atlassian Forge** apps (running serverless Node.js functions inside Atlassian's isolated compute). A Forge merge check subscribes to `avi:bitbucket:merged:pullrequest` or `check` events and returns `{ success: false, message: "..." }` to block the merge button.

```javascript
// Forge custom merge check handler (src/index.js)
export async function checkMigrationApproval(event, context) {
  const { workspace, repository, pullrequest } = event;
  // Fetch diffstat via Forge Bitbucket API
  const res = await api
    .asApp()
    .requestBitbucket(
      route`/2.0/repositories/${workspace.uuid}/${repository.uuid}/pullrequests/${pullrequest.id}/diffstat`
    );
  const diff = await res.json();

  const touchesMigrations = (diff.values || []).some((entry) =>
    entry.new?.path?.startsWith("db/migrations/")
  );

  if (!touchesMigrations) {
    return { success: true };
  }

  const hasDbaApproval = (pullrequest.participants || []).some(
    (p) => p.approved && p.user?.nickname?.startsWith("dba-")
  );

  return hasDbaApproval
    ? { success: true }
    : {
        success: false,
        message: "Changes under db/migrations/ require approval from a DBA reviewer."
      };
}
```

> [!WARNING]
> **Merge-check deadlock failure mode:** Setting `require_passing_builds_to_merge` to `N` checks *total* successful commit status keys on the tip commit, not *specific* pipeline names. If a repository uses path-filtered Pipelines or monorepo conditional jobs that skip builds on docs-only PRs, the commit receives `0` build statuses and the PR deadlocks indefinitely. Mitigate this by emitting a lightweight `ci/skip-gate` status or configuring conditional checks via Forge.

## Scaling Reads, Caching, and Mirroring

Large engineering organizations with distributed offices and heavy CI fleets saturate a single Git origin with `git fetch` and `git clone` traffic, which is CPU-bound on `git-upload-pack` packfile generation.

### Bitbucket Data Center Smart Mirrors

Bitbucket Data Center addresses read scaling with **Smart Mirrors**—dedicated read-only nodes deployed close to remote offices or inside CI VPCs:

1. Developers or CI runners clone from `ssh://mirror-eu.internal:7999/proj/repo.git`.
2. When the origin receives a `git push`, it broadcasts a ref-change event to mirrors, which immediately fetch the delta objects.
3. Smart Mirrors serve `git-upload-pack` locally and proxy `git-receive-pack` (pushes) transparently back to the primary cluster, or reject pushes depending on mirror topology.

### Bitbucket Cloud Scaling Controls

Bitbucket Cloud does not expose Smart Mirrors to customers. Instead, high-scale teams reduce packfile pressure through:

- **Shallow clones in Pipelines** (`clone: depth: 1` or `depth: 5`) to avoid transferring full commit history on every build.
- **Git LFS** for binary assets so packfiles stay small.
- **Self-hosted Pipelines Runners** with persistent local bare-mirror caches mounted on fast NVMe volumes for monorepo builds.

> [!CAUTION]
> **Smart Mirror stale-ref race:** In Bitbucket Data Center, CI jobs triggered immediately by a webhook can hit a Smart Mirror *before* the mirror finishes fetching the newly pushed commit from the primary cluster, failing with `fatal: reference is not a tree`. Always configure CI runners to either clone from the primary cluster for webhook-triggered builds or implement a short retry loop around `git fetch`.

## Audit Logging, Compliance, and Disaster Recovery

Regulated industries (SOC 2, ISO 27001, HIPAA, FedRAMP) require immutable records of who accessed repositories, changed branch permissions, exported source code, or bypassed merge checks.

- **Bitbucket Data Center** provides structured JSON audit logs categorized by coverage level (`Base`, `Advanced`, `Full`), capturing Git clone/fetch events (at `Full` coverage), permission mutations, and admin actions. Logs stream directly to SIEMs (Splunk, Datadog, Elastic) via syslog or file tailing.
- **Bitbucket Cloud** exposes workspace audit events through the Atlassian Guard organization audit log API, consolidating Jira, Confluence, and Bitbucket events under one retention policy.

For disaster recovery, Bitbucket Data Center requires **synchronized snapshots** of both the PostgreSQL database and the shared home filesystem (`/var/atlassian/application-data/bitbucket/shared`). Taking a database backup without quiescing Git writes—or restoring a database snapshot that is 10 minutes older than the filesystem snapshot—corrupts repository metadata and pull request ref pointers (`refs/pull-requests/*`). Use the Bitbucket Backup Client or filesystem-level atomic snapshots paired with database lock/quiesce hooks.

## Common Enterprise Failure Modes

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Permission inheritance surprise** | Repository admins override project-level branch restrictions | Lock project-level restrictions as non-overridable in Data Center; audit via API in Cloud |
| **Stale PR approvals after force-push** | Rebased commits retain prior approvals if reset-on-push is disabled | Enable "Reset approvals when source branch is modified" on protected branches |
| **CI pipeline lockouts on user offboarding** | Automation authenticated with personal App Passwords | Migrate all CI/automation to Repository or Project Access Tokens |
| **Backup restore split-brain** | DB and shared Git disk backed up at different timestamps | Quiesce instance or use synchronized LVM/ZFS/EBS + DB snapshots |
