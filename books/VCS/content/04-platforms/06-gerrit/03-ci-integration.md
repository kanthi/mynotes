---
title: Gerrit and CI
---

# Gerrit and CI

Gerrit does not ship a built-in CI runner. Instead, it acts as a high-integrity event emitter and gatekeeper: external CI systems subscribe to Patch Set events, fetch the exact immutable ref `refs/changes/XX/YYYY/Z`, execute builds and tests, and write back `Verified` votes and structured check results via Gerrit's REST or SSH APIs.

## Event Flow Between Gerrit and CI

Every Patch Set upload, comment trigger (such as `recheck`), or Change update emits a structured JSON event:

```text
Developer pushes PS2 ──▶ Gerrit emits patchset-created event
                             │
                             ▼ (SSH stream-events or Webhooks plugin)
                         CI Controller (Zuul / Jenkins / Buildkite)
                             │
                             ├─▶ git fetch origin refs/changes/21/4821/2
                             ├─▶ Run tests & linters
                             └─▶ POST /a/changes/4821/revisions/2/review
                                 { "labels": { "Verified": 1 } }
```

### Transport Options

1. **SSH `stream-events`:** A long-lived SSH connection (`ssh -p 29418 ci-bot@gerrit.example.com gerrit stream-events`) streams newline-delimited JSON events in real time. Low latency, but requires reconnect logic because missed events during a network drop are not replayed automatically.
2. **Webhooks Plugin (`webhooks.config`):** Sends HTTP POST payloads to CI endpoints with retry backoff, configured in `refs/meta/config:webhooks.config`.
3. **Kafka / RabbitMQ (`events-kafka` plugin):** Used in large multi-primary Gerrit deployments so CI consumers get durable, replayable event streams.

## CI Orchestrators in the Gerrit Ecosystem

### Zuul (Speculative Gating)

**Zuul** is purpose-built for Gerrit's change-based model and powers OpenStack and large automotive/telecom pipelines. Its defining capability is **speculative merging and gating**:

- If Changes `101`, `102`, and `103` are all approved and queued for submission, Zuul does not test them sequentially one by one.
- Instead, Zuul constructs speculative Git states in parallel: `main + 101`, `main + 101 + 102`, and `main + 101 + 102 + 103`.
- If `102` fails tests, Zuul immediately evicts `102` and re-tests `103` on top of `main + 101` without blocking `101` from merging.
- Zuul also supports `Depends-On: <Change-URL>` in commit messages to test cross-repository changes together before either lands.

### Jenkins and Custom Runners

For smaller teams, Jenkins (via the **Gerrit Code Review** plugin) or containerized runners (GitLab Runner, GitHub Actions self-hosted bridges, Buildkite) listen to `patchset-created` or `comment-added` events, check out `GERRIT_REFSPEC`, and post `Verified +1/-1` plus an optional **Checks API** result (`checks` plugin) that renders per-job status pills inside Gerrit's Change UI.

## Runnable CI Worker Script

The following script demonstrates the exact Git fetch and REST API review-posting flow any CI runner executes for a Gerrit Patch Set. It handles Gerrit's `)]}'` XSSI prefix and sets `Verified` alongside an inline message:

```bash
#!/usr/bin/env bash
set -euo pipefail

GERRIT_URL="${GERRIT_URL:?e.g. https://gerrit.example.com}"
GERRIT_USER="${GERRIT_USER:?CI bot username}"
GERRIT_PASS="${GERRIT_PASS:?CI bot HTTP password}"
PROJECT="${GERRIT_PROJECT:?e.g. platform/api}"
CHANGE_NUM="${CHANGE_NUM:?e.g. 4821}"
PATCHSET="${PATCHSET:?e.g. 2}"

# Compute Gerrit's 2-digit shard directory from the change number
SHARD=$(printf "%02d" $((CHANGE_NUM % 100)))
REFSPEC="refs/changes/${SHARD}/${CHANGE_NUM}/${PATCHSET}"

echo "Fetching ${REFSPEC} from ${PROJECT}..."
git fetch "${GERRIT_URL}/a/${PROJECT}" "${REFSPEC}"
git checkout --detach FETCH_HEAD

# Run test suite and capture pass/fail
if go test -race ./...; then
  VERIFIED=1
  MSG="CI passed on Patch Set ${PATCHSET}."
else
  VERIFIED=-1
  MSG="CI failed on Patch Set ${PATCHSET}. Check build logs."
fi

# Post Verified vote back to Gerrit (strip XSSI prefix on response)
curl -sfS -X POST \
  -u "${GERRIT_USER}:${GERRIT_PASS}" \
  -H "Content-Type: application/json" \
  -d "{
    \"message\": \"${MSG}\",
    \"labels\": {
      \"Verified\": ${VERIFIED}
    }
  }" \
  "${GERRIT_URL}/a/changes/${CHANGE_NUM}/revisions/${PATCHSET}/review" \
  | sed '1d' \
  | jq '{labels}'
```

> [!TIP]
> Always use `/a/` authenticated URLs (`${GERRIT_URL}/a/changes/...`) for CI API calls. Unauthenticated paths without `/a/` either return `403` on private projects or omit user-scoped capabilities.

## CI Integration Failure Modes

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **`JSON parse error` on API response** | Gerrit prepends `)]}'` on line 1 of every REST response | Always strip line 1 (`sed '1d'` or slice after first newline) before parsing JSON |
| **`403 Applying label "Verified": 1 is restricted`** | CI bot service account is not in a group granted `label-Verified = -1..+1` on `refs/heads/*` | Add the CI group to `All-Projects.git` (`refs/meta/config`) under `[access "refs/heads/*"]` |
| **Stale `Verified+1` from superseded Patch Set** | CI job finishes slowly on `PS1` after `PS2` was already pushed, or posts to `/revisions/current/` | Always post votes to the explicit `${PATCHSET}` number (never `current`) and cancel superseded builds on `patchset-created` |
| **Missed builds after network blip** | `gerrit stream-events` dropped during switchover or pod restart | Use `events-kafka` / `webhooks` with retries, or configure periodic polling fallback for open unverified changes |
| **Testing against stale `main`** | CI checks out `FETCH_HEAD` as-is without merging `main` locally | Rebase or merge `origin/main` into `FETCH_HEAD` in CI before running tests, or use Zuul speculative gating |
