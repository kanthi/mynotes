---
title: 2 AM Production Debugging
---

# 2 AM Production Debugging

During an active production incident, `git bisect` is a surgical tool—but only if you protect your local state, establish reliable bounds fast, and avoid bisecting in an environment that alters the symptom.

## Isolate the Bisect in a Worktree

Never run `git bisect` in the same working tree where you are drafting hotfixes or inspecting production configs. A bisect checks out historical commits in detached `HEAD` and frequently modifies files across the tree. Create an ephemeral worktree instead:

```bash
# Create an isolated worktree at the failing production tag/commit
git worktree add --detach /tmp/incident-bisect prod-2026.03.18

cd /tmp/incident-bisect
git bisect start HEAD prod-2026.03.10
```

When the incident is over, remove the worktree cleanly without touching your main checkout:

```bash
cd -
git worktree remove --force /tmp/incident-bisect
```

## Establishing Bounds Under Pressure

You rarely start an incident knowing the exact `good` commit. Narrow the bounds before starting the binary search:

1. **Check deployment tags and release branches**: Compare the currently deployed SHA against the previous stable release tag (`git log --oneline prod-prev..prod-curr`).
2. **Use `git log` binary-probing manually if needed**: If the previous tag is missing, test a commit from 7 days ago (`main@{7.days.ago}`) or 50 commits back (`HEAD~50`).
3. **Avoid `--first-parent` blindness vs. speed**: Start with `--first-parent` if `main` has hundreds of feature-branch commits, because deployment pipelines almost always deploy from `main`. Once you find the offending merge commit $M$, inspect `git show $M` or bisect `M^1..M^2` if $M$ is large.

```bash
# Fast bound check on production deploy history
git log --first-parent --oneline -n 20 prod-curr
```

## Bisecting Without a Unit Test

Many 2 AM incidents do not have a failing unit test yet. Instead, you have a log signature, a memory growth rate, a broken HTTP endpoint, or a bad build artifact. Write a minimal reproduction harness that tests the production symptom directly:

- **HTTP / API regression**: Start the service on an ephemeral port, curl the failing endpoint, assert the status code or JSON payload, and kill the process in a `trap`.
- **CLI / data corruption**: Run the binary against a captured production payload in `/tmp/repro-payload.json` and check the output checksum or schema.
- **Performance / latency regression**: Measure wall-clock time or allocation count and fail if it exceeds a threshold (for example, `> 200ms` vs `< 20ms`).

```bash
#!/usr/bin/env bash
set -uo pipefail

PORT=18923
PID=""
cleanup() {
  [[ -n "$PID" ]] && kill "$PID" 2>/dev/null || true
}
trap cleanup EXIT

go build -o /tmp/incident-srv ./cmd/server || exit 125
/tmp/incident-srv --port "$PORT" >/tmp/srv.log 2>&1 &
PID=$!

# Wait briefly for readiness
for _ in $(seq 1 20); do
  if curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null; then
    break
  fi
  sleep 0.1
done

status=$(curl -s -o /dev/null -w '%{http_code}' \
  -X POST "http://127.0.0.1:$PORT/v1/checkout" \
  -H 'Content-Type: application/json' \
  -d @/tmp/repro-payload.json)

[[ "$status" == "200" ]]
```

> [!IMPORTANT]
> Always register a `trap cleanup EXIT` handler in server-spawning bisect scripts. A leaked background process holding port `18923` causes every subsequent commit in the bisect to fail binding the port and falsely report `bad`.

## When Bisect Is the Wrong Tool

`git bisect` isolates *code* changes between two commits. It will waste precious minutes if the incident is caused by something outside the repository's commit graph:

- **External state or config**: Database schema drift, expired TLS certificates, feature flags, or upstream API changes. Checking out an older commit against the same broken external dependency fails everywhere.
- **Missing commit history (shallow clone)**: CI runners often clone with `--depth=1` or `--depth=50`. If the `good` commit is outside the shallow boundary, `git bisect` cannot traverse past the graft. Run `git fetch --unshallow` (or `git fetch --deepen=500`) first.
- **Only 3–5 commits changed**: If `git log --oneline prev..curr` shows 4 commits, reading `git diff prev..curr` is faster than building and testing 3 midpoints.

## From Culprit Commit to Safe Rollback

Once `git bisect` prints the first bad commit `<bad-sha>`:

1. **Confirm the transition**: Check `git show <bad-sha>` and verify whether reverting it cleanly resolves the symptom.
2. **Prefer `git revert` over `git reset` on shared branches**: Create a forward revert commit (`git revert <bad-sha>`) so deployment pipelines and teammates' histories remain consistent. If `<bad-sha>` is a merge commit, specify `-m 1` (`git revert -m 1 <bad-sha>`) to revert relative to the mainline parent.
3. **Preserve the reproducer**: Convert `/tmp/repro-payload.json` and your bisect script into a permanent regression test in the repository before closing the postmortem.

> [!CAUTION]
> Never force-push a `git reset --hard` onto a production release branch during an incident unless your team explicitly operates on ephemeral release branches; `git revert` preserves auditability and avoids breaking concurrent hotfix branches.

Related chapters: [Binary Searching Bugs with Git Bisect](01-binary-search-bugs.md), [Automate Bisect with Tests](02-automate-with-tests.md), and [Hands-On: git bisect](04-hands-on-bisect.md).
