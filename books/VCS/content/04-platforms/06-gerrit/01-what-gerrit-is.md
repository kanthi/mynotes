---
title: What Gerrit Is
---

# What Gerrit Is

Gerrit Code Review is a self-hosted, open-source Git server and code review platform built around Java and **JGit**. Originally created at Google to mirror the workflow of Google's internal Mondrian/Critique review tools on top of Git (specifically for the Android Open Source Project), Gerrit remains the standard platform in 2025–2026 for Android, ChromiumOS, LibreOffice, Wikimedia, and large automotive/embedded/telecom engineering organizations.

## Architecture: JGit Server, NoteDb, and Secondary Index

Unlike GitLab or Forgejo—which wrap the standard C `git` binary with HTTP/SSH hooks and store review metadata in PostgreSQL—Gerrit embeds the Git protocol directly in the JVM:

```text
Developer / CI ──(SSH :29418 / HTTPS)──▶ Gerrit JVM (Apache MINA SSHD + Jetty)
                                             │
                       ┌─────────────────────┼─────────────────────┐
                       ▼                     ▼                     ▼
                 JGit Storage          Lucene / OpenSearch    Plugin Host
             (Bare Git + NoteDb)       (Secondary Index)    (Checks, Replication)
```

1. **Authoritative Git + NoteDb Storage:** Every repository is a bare Git repository on disk. Review metadata lives in `refs/changes/*/meta` and `refs/meta/config` inside the same repository, alongside two special system repositories:
   - **`All-Projects.git`:** Root repository whose `refs/meta/config` defines global ACLs, default labels (`Code-Review`, `Verified`), and inheritable Submit Requirements for every project on the server.
   - **`All-Users.git`:** Stores user accounts, SSH public keys, HTTP credentials, and user preferences as Git refs (`refs/users/XX/YYYY`).
2. **Secondary Index (Lucene or OpenSearch):** Because scanning thousands of `refs/changes/*/meta` branches for queries like `status:open label:Code-Review+2` would be too slow, Gerrit maintains a secondary search index. In single-node setups, embedded Apache Lucene runs in-process; multi-primary HA clusters share an external OpenSearch/Elasticsearch index.
3. **Submit Requirements Engine:** Evaluates declarative rules (`project.config`) to determine whether a Change's **Submit** button is enabled. Since Gerrit 3.5+, declarative **Submit Requirements** have replaced legacy Prolog `rules.pl` files (which are deprecated and removed in newer Gerrit releases).
4. **Plugin Architecture:** Core Gerrit focuses strictly on Git hosting and code review. Issue tracking, CI execution, repository mirroring, and multi-site replication are handled via Java plugins (`replication`, `checks`, `webhooks`, `delete-project`, `uploadvalidator`).

## Gerrit vs. Pull-Request Forges

| Dimension | Gerrit | GitHub / GitLab / Bitbucket |
| :--- | :--- | :--- |
| **Review Unit** | Single commit (`Change-Id`) | Branch of 1–N commits (PR/MR) |
| **Push Target** | Magic ref `refs/for/<branch>` | Feature branch `refs/heads/<feature>` |
| **Stacked Diffs** | Native (relation chains) | Manual / third-party CLI tools |
| **Access Control** | Inherited `refs/meta/config` per ref pattern | Web UI / API roles per repo or org |
| **Built-in CI** | None (external CI via `stream-events`/webhooks) | Integrated (Actions / GitLab CI / Pipelines) |
| **Metadata Store** | NoteDb (inside Git refs) | Relational DB (PostgreSQL / MySQL) |

## Submit Strategies

When a Change passes all Submit Requirements and an authorized user clicks **Submit** (or automation triggers submission via API), Gerrit integrates the Patch Set into the target branch using the project's configured submit type:

- **`REBASE_IF_NECESSARY` / `REBASE_ALWAYS`:** Rebases the commit onto the tip of the target branch (preserving linear history and adding `Reviewed-by` / `Tested-by` footers when configured).
- **`CHERRY_PICK`:** Cherry-picks the single commit onto the target branch without bringing unsubmitted parent changes—useful when changes are independent, dangerous when relation chains depend on parent commits.
- **`FAST_FORWARD_ONLY`:** Requires the Change's parent to be the exact tip of the target branch; guarantees the exact tested SHA-1 lands unmodified.
- **`MERGE_IF_NECESSARY`:** Creates a merge commit if fast-forward is impossible.

## Inspecting Gerrit Configuration and State

Because Gerrit stores project configuration inside Git, administrators inspect and version-control ACLs by fetching `refs/meta/config` directly:

```bash
# Fetch a project's configuration branch without touching source branches
git fetch origin refs/meta/config:refs/remotes/origin/meta-config
git show origin/meta-config:project.config
```

Querying open changes uses Gerrit's SSH interface (port `29418` by default) or its REST API. Note that Gerrit prepends `)]}'` to all REST JSON responses as an XSSI defense—scripts must strip the first line before piping to `jq`:

```bash
# Query open changes in project 'platform/api' via REST API
curl -sfS "https://gerrit.example.com/a/changes/?q=project:platform/api+status:open&o=LABELS" \
  -u "${GERRIT_USER}:${GERRIT_HTTP_PASSWORD}" \
  | sed '1d' \
  | jq '.[] | {number: ._number, subject, owner: .owner.name, cr: .labels["Code-Review"].approved.name}'
```

## Operational Failure Modes

- **Lucene Index Drift:** If an unclean shutdown or disk-full event interrupts indexing, search queries (`status:open`) return stale results even though NoteDb has the true state. Recover by running `gerrit index changes` offline or via online reindex.
- **Locking Out Admins via `All-Projects.git`:** Because ACLs are Git commits on `refs/meta/config`, pushing a malformed `project.config` or removing `Administrators` from `refs/*` locks out the web UI. Recovery requires cloning `All-Projects.git` directly on the server filesystem and pushing a corrected `refs/meta/config`.
- **Unbounded `refs/changes/` Growth:** Every Patch Set ever uploaded remains in `refs/changes/*` forever unless garbage-collected. Large repositories with active CI bots must run `jgit gc` (or Gerrit's `gc` plugin) regularly to pack loose objects and keep `git-upload-pack` negotiation fast.
