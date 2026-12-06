---
title: Change-Ids, Drafts, Approvals
---

# Change-Ids, Drafts, Approvals

Gerrit's day-to-day workflow revolves around three mechanisms: `Change-Id` footers that bind local amends to server-side Changes, push options that control visibility (`wip`, `private`, `ready`), and label-based voting evaluated by declarative Submit Requirements.

## How `Change-Id` Works

A `Change-Id` is a 41-character identifier (`I` followed by 40 hex digits) placed in the last paragraph (the footer) of a commit message:

```text
auth: enforce Ed25519 signature check on webhook payloads

Reject unsigned webhook deliveries when strict_mode is enabled in
gateway.yaml instead of falling back to HMAC-SHA1.

Change-Id: I9c4e2b1d7f0a83e65c1b2d3e4f5a6b7c8d9e0f1a
```

### Installing and Triggering the `commit-msg` Hook

Gerrit generates this ID client-side via a `commit-msg` Git hook downloaded from the Gerrit server:

```bash
# Download the hook into the repository's .git/hooks directory
curl -sfLo .git/hooks/commit-msg https://gerrit.example.com/tools/hooks/commit-msg
chmod +x .git/hooks/commit-msg
```

Whenever you run `git commit`, the hook hashes the tree, parent, author, committer, and timestamp to produce a unique `Change-Id`. When you later run `git commit --amend` to address review feedback, the hook detects the existing `Change-Id:` line and **preserves it**. Pushing again to `refs/for/main` uploads **Patch Set 2** to the same Change instead of creating a duplicate.

> [!IMPORTANT]
> If a repository enforces `Require Change-Id in commit message` (the default on almost all Gerrit projects), pushing a commit without a `Change-Id:` footer is rejected immediately with `missing Change-Id in message footer`. Run `git commit --amend --no-edit` after installing the hook to generate one retroactively.

## Work-in-Progress, Private Changes, and Push Options

Modern Gerrit (3.x+) replaced the legacy `refs/drafts/*` namespace with two orthogonal flags—**Work-in-Progress (`wip`)** and **Private (`private`)**—controlled directly via `git push` ref options (`%`):

| Push Command | Effect |
| :--- | :--- |
| `git push origin HEAD:refs/for/main%wip` | Uploads change in `WIP` state; suppresses email notifications to reviewers |
| `git push origin HEAD:refs/for/main%private` | Visible only to the owner and explicitly added reviewers |
| `git push origin HEAD:refs/for/main%ready` | Transitions a `WIP` change to `Active` and notifies reviewers |
| `git push origin HEAD:refs/for/main%r=alice@example.com,cc=bob@example.com` | Assigns reviewers (`r`) and CCs (`cc`) at push time |
| `git push origin HEAD:refs/for/main%topic=oauth-v2` | Groups related changes across branches or repositories under one topic |
| `git push origin HEAD:refs/for/main%l=Code-Review+2` | Votes while pushing (if permitted by ACLs) |

Using `%topic=` across multiple repositories enables **atomic cross-repo review**: Gerrit links all changes sharing the topic in the UI and, when `change.submitWholeTopic = true` is enabled on the server, submits them together.

## Labels, Sticky Votes, and Submit Requirements

Gerrit decouples **approval voting** (labels) from **submission gating** (Submit Requirements).

### Standard Labels

- **`Code-Review` (`-2` to `+2`):**
  - `+2`: Looks good to me, approved (usually restricted to project maintainers).
  - `+1`: Looks good to me, but someone else must approve.
  - `0`: No score.
  - `-1`: I would prefer this is not submitted as-is.
  - `-2`: Do not submit (a **hard veto** that blocks submission until the same reviewer clears it).
- **`Verified` (`-1` to `+1`):** Typically reserved for CI service accounts (`+1` pass, `-1` fail).

### Sticky Votes with `copyCondition`

By default, uploading a new Patch Set resets votes so stale approvals cannot mask newly introduced bugs. However, resetting a maintainer's `+2` after a trivial commit-message edit or a clean rebase wastes review bandwidth. Gerrit solves this in `project.config` using `copyCondition` expressions:

```ini
[label "Code-Review"]
  function = NoBlock
  value = -2 This shall not be submitted
  value = -1 I would prefer this is not submitted as-is
  value = 0 No score
  value = +1 Looks good to me, but someone else must approve
  value = +2 Looks good to me, approved
  copyCondition = changekind:NO_CODE_CHANGE OR changekind:TRIVIAL_REBASE OR is:MIN
```

- `changekind:NO_CODE_CHANGE`: Preserves votes when only the commit message changed.
- `changekind:TRIVIAL_REBASE`: Preserves `+2` when the parent commit moved but the patch diff is identical.
- `is:MIN`: Keeps `-2` vetoes sticky across new Patch Sets until the reviewer explicitly withdraws them.

### Declarative Submit Requirements

In modern Gerrit, `submit-requirement` blocks in `refs/meta/config:project.config` define the exact boolean predicates required to enable the Submit button:

```ini
[submit-requirement "Code-Review"]
  description = At least one +2 from a non-author, with no -2 vetoes
  applicableIf = -branch:refs/meta/config
  submittableIf = label:Code-Review=MAX,user=non_uploader AND -label:Code-Review=MIN
  canOverrideInChildProjects = true

[submit-requirement "Verified"]
  description = CI must pass on the current patch set
  submittableIf = label:Verified=MAX AND -label:Verified=MIN
  canOverrideInChildProjects = true
```

Notice `user=non_uploader`: this single predicate enforces two-person review by preventing the Patch Set uploader from self-approving `+2`.

## Common Workflow Failure Modes

| Failure Mode | Cause | Resolution |
| :--- | :--- | :--- |
| **`missing Change-Id` on push** | `commit-msg` hook not installed before committing | Install hook, run `git commit --amend --no-edit`, push again |
| **Accidental `Change-Id` collision** | Cherry-picking a commit to another branch creates a new `(branch, Change-Id)` pair, which is valid—but copying a `Change-Id` into an unrelated commit on the *same* branch overwrites the old Change | Never copy-paste `Change-Id` footers manually; let the hook generate fresh IDs for new commits |
| **Submit button stays disabled despite `+2`** | Unresolved comments (`has:unresolved`), missing `Verified+1`, or unsubmitted parent Change in a relation chain | Check the Submit Requirements panel in the Change UI to see the exact failing predicate |
| **`-2` veto remains after fixing code** | `is:MIN` keeps `-2` sticky across Patch Sets | Ping the blocking reviewer to re-evaluate and vote `0` or `+1/+2` |
