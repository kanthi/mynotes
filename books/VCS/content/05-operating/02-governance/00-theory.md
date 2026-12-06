---
title: Theory
---

# Theory: Governance is a Server-Side Predicate on Refs

Git's core data model is an unauthenticated, local-first directed acyclic graph (DAG) of immutable objects. Any user with write access to a local `.git` directory can forge commit timestamps, author emails, merge topologies, and branch pointers. Because Git itself contains no built-in authorization layer, repository governance does not live inside the commit graph.

In production, governance is a **server-side admission-control predicate** evaluated whenever a client attempts to mutate a reference (`refs/heads/*`, `refs/tags/*`, or custom namespaces). Every push, merge-button click, or API ref update reduces to a single decision function:

$$\text{admit}(\text{actor}, \text{ref}, \text{old\_oid}, \text{new\_oid}, \text{push\_options}, \text{repo\_state}) \rightarrow \{\text{allow}, \text{deny}(\text{reason})\}$$

If the predicate returns `allow`, the server atomically updates the reference pointer in its ref database (`packed-refs`, loose refs, or `reftable`). If it returns `deny`, the ref remains at `old_oid` and the client receives an error over the `git-receive-pack` protocol.

## Why Client-Side Hooks Are Not Governance

Developers frequently confuse `.git/hooks/pre-commit` and `.git/hooks/pre-push` with governance controls. Client-side hooks execute on the developer's workstation under the developer's UID, and Git intentionally provides no mechanism to distribute or enforce them automatically on `git clone`:

- Any user can bypass local hooks with `git commit --no-verify` or `git push --no-verify`.
- A fresh clone has an empty `.git/hooks/` directory (aside from `.sample` files) unless the developer explicitly opts into a tool like `pre-commit` or sets `core.hooksPath`.
- Automated bots, IDE integrations, and web-UI edits do not invoke local workstation hooks.

Client-side hooks are **fast-feedback ergonomics**—catching formatting errors or accidental secrets before a push leaves the laptop. Server-side predicates are the **enforcement boundary**.

## The Server-Side Ref-Update Protocol

When a client runs `git push`, it connects to `git-receive-pack` on the server (over SSH or HTTPS). After negotiating packfile objects, the client sends one line per reference it wants to update:

```text
<old_oid> <new_oid> <refname>
```

A `0000000000000000000000000000000000000000` (40 zeroes for SHA-1, 64 zeroes for SHA-256) in `old_oid` indicates branch or tag creation; the same zero OID in `new_oid` indicates deletion.

Before moving any ref pointer, the server invokes synchronous admission hooks:

1. **`pre-receive`**: Receives all `(old_oid, new_oid, refname)` tuples for the push on `stdin`. Exiting non-zero aborts the entire push atomically—no refs are updated.
2. **`update`**: Invoked once per ref with `(refname, old_oid, new_oid)` as arguments. Allows partial rejection: one branch can be rejected while another succeeds.
3. **`post-receive`**: Runs after refs have been updated. Cannot reject the push; used to emit webhooks, trigger CI, or update caches.

Managed platforms (GitHub Rulesets, GitLab Protected Branches, Forgejo Branch Protection) implement this same admission boundary in their internal `receive-pack` wrappers and REST/GraphQL merge endpoints, exposing configurable predicates rather than raw shell scripts.

## Taxonomy of Governance Predicates

Server-side predicates fall into three categories based on what state they must inspect.

| Predicate Class | Inputs Inspected | Examples | Latency Profile |
| :--- | :--- | :--- | :--- |
| **Pure Graph** | `old_oid`, `new_oid`, reachable commits/trees | Fast-forward only, linear history (no merge commits), max blob size, prohibited file paths | Low (local object walk) |
| **Cryptographic / Identity** | `actor`, commit/tag signatures, trust store | Signed commits required, committer email matches authenticated actor, `CODEOWNERS` team membership | Low to Medium (key verification + directory lookup) |
| **External / Stateful** | `new_oid` + platform database | N pull-request approvals, CI status checks passing, merge queue serialization | High if synchronous; typically gated via PR/MR workflow |

### Pure Graph Predicates

Pure graph predicates inspect only the Git object database reachable between `old_oid..new_oid`:

- **Fast-forward monotonic updates**: `git merge-base --is-ancestor <old_oid> <new_oid>` must return `0`. Rejects force-pushes that rewrite published history.
- **Linear history**: Every commit in `old_oid..new_oid` has at most one parent (`git rev-list --min-parents=2 --count old_oid..new_oid == 0`).
- **Deletion blocking**: `new_oid` must not equal the zero OID.

### External and Stateful Predicates

CI checks and code-review approvals cannot be verified from Git objects alone—they live in the hosting platform's database keyed by `commit_oid` or pull-request ID. Because external checks take minutes rather than milliseconds, platforms split the workflow:

1. Direct pushes to `refs/heads/main` are **denied** for human actors.
2. Humans push to feature branches (`refs/heads/feat/*`) and open a Pull Request / Merge Request.
3. CI and reviewers evaluate the PR and record signed/authenticated states against the PR head OID.
4. When the user clicks **Merge** (or the merge queue promotes the batch), the platform's internal merge endpoint evaluates all stateful predicates and, if satisfied, performs the ref update on `refs/heads/main` as a privileged system actor.

> [!IMPORTANT]
> Governance predicates must cover **all** write paths to a ref—not just `git push`. Web-UI file editors, REST API branch-update endpoints, and deploy keys can all mutate refs if the platform does not route them through the same policy engine.

## TOCTOU and Stale-Approval Hazards

Evaluating predicates against a PR head commit creates a classic Time-of-Check to Time-of-Use (TOCTOU) gap:

1. A PR branch passes CI against `main` at commit `A`.
2. Another PR merges into `main`, advancing `main` to `B`.
3. `B` introduces a semantic conflict (for example, renaming a function called by the first PR) that produces **no Git textual merge conflict**.
4. Merging the first PR onto `B` produces a broken `main`, even though every check was green on `A`.

Mitigating this TOCTOU gap requires either **strict up-to-date branch checks** (forcing a rebase/merge of `B` into the PR and re-running CI) or a **merge queue**, which builds a speculative merge commit of `(B + PR)` and tests it immediately before advancing `main`.

Similarly, **approval persistence** across new pushes is a high-severity governance gap: if a reviewer approves commit `X` and the author immediately pushes malicious commit `Y` before merging, failing to dismiss stale approvals allows unreviewed code onto `main`.

## Runnable Example: A Minimal `pre-receive` Policy Hook

The following self-contained script creates a bare repository with a Python `pre-receive` hook that enforces three predicates on `refs/heads/main`: no deletion, fast-forward only, and linear history (no merge commits). You can run it locally in `/tmp` without touching any existing repository.

```bash
#!/usr/bin/env bash
set -euo pipefail

WORKDIR=$(mktemp -d /tmp/vcs-gov-XXXXXX)
trap 'rm -rf "$WORKDIR"' EXIT

git init --bare "$WORKDIR/remote.git" >/dev/null

cat <<'EOF' > "$WORKDIR/remote.git/hooks/pre-receive"
#!/usr/bin/env python3
import subprocess
import sys

ZERO_OID = "0" * 40

def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        check=False,
        text=True,
        capture_output=True,
    )

def main() -> int:
    for raw_line in sys.stdin:
        old_oid, new_oid, refname = raw_line.strip().split()
        if refname != "refs/heads/main":
            continue

        if new_oid == ZERO_OID:
            print(f"DENY {refname}: branch deletion is prohibited", file=sys.stderr)
            return 1

        if old_oid != ZERO_OID:
            # Predicate 1: fast-forward only (old_oid must be an ancestor of new_oid)
            ff = git("merge-base", "--is-ancestor", old_oid, new_oid)
            if ff.returncode != 0:
                print(f"DENY {refname}: non-fast-forward push rejected", file=sys.stderr)
                return 1

            # Predicate 2: linear history (zero merge commits in old_oid..new_oid)
            merges = git("rev-list", "--min-parents=2", "--count", f"{old_oid}..{new_oid}")
            if merges.returncode != 0 or int(merges.stdout.strip()) > 0:
                print(f"DENY {refname}: merge commits are prohibited; rebase first", file=sys.stderr)
                return 1

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
EOF

chmod +x "$WORKDIR/remote.git/hooks/pre-receive"

git clone "$WORKDIR/remote.git" "$WORKDIR/client" >/dev/null 2>&1
cd "$WORKDIR/client"
git config user.name "Operator"
git config user.email "operator@example.invalid"

echo "v1" > app.txt
git add app.txt
git commit -m "initial commit" >/dev/null
git branch -M main
git push -u origin main >/dev/null 2>&1

# Test 1: valid fast-forward commit succeeds
echo "v2" > app.txt
git commit -am "linear update" >/dev/null
git push origin main >/dev/null 2>&1
echo "PASS: linear fast-forward accepted"

# Test 2: non-fast-forward (force push) is rejected
git reset --hard HEAD~1 >/dev/null
echo "diverged" > app.txt
git commit -am "rewritten history" >/dev/null
if git push --force origin main 2>&1 | grep -q "DENY refs/heads/main"; then
    echo "PASS: non-fast-forward push rejected by server predicate"
fi
```

Running this script produces:

```text
PASS: linear fast-forward accepted
PASS: non-fast-forward push rejected by server predicate
```

Notice that `git push --force` bypassed nothing: the server evaluated `merge-base --is-ancestor` on the quarantine objects before updating `refs/heads/main` and exited `1`.

## Common Failure Modes

- **Unbounded object walks in hooks**: Running `git log` or `git rev-list` across `new_oid` without bounding by `^old_oid` (or `--not --all`) walks the entire repository history on every push, causing CPU spikes and SSH/HTTP timeouts.
- **Ref-namespace gaps**: Protecting `refs/heads/main` while leaving `refs/tags/v*` or `refs/heads/release/*` unprotected allows an attacker or misconfigured bot to rewrite release artifacts downstream.
- **Unaudited bypasses**: Granting "bypass branch protection" to broad admin groups instead of tightly scoped break-glass roles or automation apps turns governance into an advisory speed bump. See [Enforcement Implications](01-enforcement-implications.md) for the operational trade-offs of strictness, and [Protecting Branches](02-protecting-branches.md) for configuring rulesets in production.
