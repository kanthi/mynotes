---
title: External CI
---

# External CI

When a Git forge focuses on repository hosting, code review, and access control while a dedicated system executes builds—such as Buildkite, Woodpecker CI, Jenkins, Tekton, or CircleCI—the integration relies on two asynchronous contracts: **outbound webhooks** from the forge to the CI control plane, and **inbound status/check API calls** from the CI control plane back to the forge.

Separating source hosting from build execution allows heterogeneous compute fleets (bare-metal GPUs, macOS signing nodes, specialized FPGA testbeds) and multi-forge aggregation under a single CI scheduler. The trade-off is distributed state: the forge and the CI engine must stay synchronized across network partitions, webhook retries, and force-pushes.

## Event Ingestion and Verification

Every external CI integration begins with a webhook subscription on the forge for `push`, `pull_request` (or `merge_request`), and `issue_comment` (for `/retest` commands) events. Because webhook endpoints are publicly reachable or exposed across network boundaries, the CI ingress must authenticate every payload before scheduling work.

Forges sign webhook bodies using an HMAC-SHA256 digest computed with a shared secret and transmitted in a header (`X-Hub-Signature-256` on GitHub and Forgejo, or `X-Gitlab-Token` for static token matching on GitLab). Always compare signatures in constant time to prevent timing side-channel attacks.

```python
import hashlib
import hmac
import json
from http.server import BaseHTTPRequestHandler, HTTPServer


WEBHOOK_SECRET = b"replace-with-kms-managed-secret"


def verify_signature(payload: bytes, header_sig: str | None) -> bool:
    """Verify sha256=<hex> HMAC header in constant time."""
    if not header_sig or not header_sig.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_sig)


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        sig = self.headers.get("X-Hub-Signature-256")

        if not verify_signature(body, sig):
            self.send_response(401)
            self.end_headers()
            return

        delivery_id = self.headers.get("X-GitHub-Delivery", "")
        event_type = self.headers.get("X-GitHub-Event", "")
        payload = json.loads(body)

        # Acknowledge receipt immediately; enqueue for asynchronous processing.
        # Dedup on delivery_id in Redis/Postgres before scheduling a pipeline.
        print(f"Accepted {event_type} delivery={delivery_id} repo={payload.get('repository', {}).get('full_name')}")
        self.send_response(202)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), WebhookHandler).serve_forever()
```

> [!IMPORTANT]
> Never execute pipeline parsing or Git fetches synchronously inside the HTTP webhook handler. Forges enforce strict delivery timeouts (typically 10 seconds); slow handlers trigger timeouts and duplicate retries. Enqueue the verified payload onto a durable broker (NATS, RabbitMQ, SQS, or PostgreSQL `SKIP LOCKED`) and return `202 Accepted` immediately.

### Idempotency and Out-of-Order Delivery

Network retries and webhook replays mean the same `X-GitHub-Delivery` (or `X-Gitlab-Event-UUID`) can arrive multiple times, and two rapid pushes to the same branch can arrive out of order. A production ingress handles both:

1. **Deduplicate on delivery UUID**: Store processed delivery IDs with a 24-hour TTL so retried deliveries do not spawn duplicate builds.
2. **Track monotonic timestamps or commit ancestry**: Before starting a job for a branch update, verify that the target commit has not already been superseded by a newer `after` SHA recorded for that ref, or enable auto-cancellation of superseded runs.

For a deeper breakdown of webhook payload schemas, retry backoff, and TLS mutual authentication, see [Webhooks](01-webhooks.md).

## Authentication: Forge Apps and OIDC Over Static PATs

Legacy external CI setups relied on a "machine user" Personal Access Token (PAT) stored in Jenkins or Buildkite to clone private repositories and post commit statuses. Static PATs create two operational hazards: they are tied to an individual account's permissions (often over-privileged across dozens of repositories), and they do not expire automatically.

Modern integrations use **GitHub Apps** (or equivalent scoped OAuth apps / project access tokens on GitLab and Forgejo):

- **Short-lived installation tokens**: The CI controller signs a JWT with its RSA private key, exchanges it for a 1-hour installation token scoped strictly to `contents:read` and `checks:write`, and never persists long-lived Git credentials on runners.
- **Check Runs API over Commit Statuses**: While the legacy Commit Status API (`POST /repos/{owner}/{repo}/statuses/{sha}`) only accepts a single state, description, and target URL, the **Check Runs API** (`POST /repos/{owner}/{repo}/check-runs`) supports rich Markdown summaries, inline file annotations (linting errors directly on diff lines), and re-run buttons in the forge UI.

```bash
# Example: Posting a Check Run update using an installation token
curl -fsSL -X POST \
  -H "Authorization: Bearer ${INSTALLATION_TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/acme/payments/check-runs" \
  -d '{
    "name": "integration-tests",
    "head_sha": "a1b2c3d4e5f6789012345678901234567890abcd",
    "status": "completed",
    "conclusion": "failure",
    "details_url": "https://ci.acme.internal/builds/4821",
    "output": {
      "title": "2 integration tests failed",
      "summary": "See full trace in Buildkite job #4821.",
      "annotations": [
        {
          "path": "internal/ledger/reconcile_test.go",
          "start_line": 84,
          "end_line": 84,
          "annotation_level": "failure",
          "message": "expected balance 1000, got 950"
        }
      ]
    }
  }'
```

## Checkout Semantics: Head Ref vs Merge Ref

When an external CI system builds a pull request, checking out the PR branch head (`refs/heads/feature-x`) tests the branch in isolation—not the code that will actually exist after merging into `main`. If `main` has advanced with a breaking API change that does not cause a textual merge conflict, testing the branch head alone produces a false green check.

Forges expose a synthetic **merge ref** (`refs/pull/<pr_number>/merge` on GitHub/Forgejo, `refs/merge-requests/<mr_iid>/merge` on GitLab) that represents a trial merge of the PR head onto the current base branch:

```bash
# Fetch and test the exact trial-merge commit without mutating local branches
git fetch origin "+refs/pull/${PR_NUMBER}/merge:refs/remotes/origin/pr-${PR_NUMBER}-merge"
git checkout --detach "refs/remotes/origin/pr-${PR_NUMBER}-merge"
```

> [!WARNING]
> Because `refs/pull/<n>/merge` is recomputed asynchronously by the forge whenever `main` moves, an external CI runner fetching immediately after a webhook may encounter a stale or missing merge ref. Poll the PR API field `mergeable_state` (or check that the merge commit's parents match the expected `base.sha` and `head.sha`) before running tests, and fall back gracefully if there is a merge conflict.

## Security Boundaries for Fork Pull Requests

In open-source or inner-source repositories where untrusted forks can open pull requests, external CI systems must enforce strict isolation before running pipeline definitions from the PR branch. Unlike [Native CI](02-native-ci.md), where the forge natively withholds repository secrets on `pull_request` events from forks, an external CI controller only enforces what you configure.

Never inject deployment credentials, signing keys, or internal artifact-registry write tokens into builds triggered by `pull_request` from a fork. If a pipeline definition file (such as `.buildkite/pipeline.yml` or `Jenkinsfile`) lives inside the repository, an attacker can modify it in a PR to exfiltrate environment variables or pivot into internal networks.

Mitigate this by:

1. **Requiring maintainer approval** (e.g., a `/ok-to-test` comment or forge approval gate) before scheduling external runners on fork PRs.
2. **Isolating untrusted runners** in a separate network VLAN/VPC with zero access to internal metadata endpoints (`169.254.169.254`), production clusters, or shared build caches.
3. **Splitting untrusted build steps from trusted publishing**: Run tests in an unprivileged sandbox; run artifact signing and deployment only on protected branch pushes or merge-queue events.

## Common Failure Modes

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **Stale required check blocks merge** | Force-push updates PR `head_sha`, or CI job crashes before posting final status. | Report `in_progress` immediately on enqueue; configure a watchdog timeout to mark dead jobs `failure`; attach checks to the latest `head_sha`. |
| **API rate-limit exhaustion** | Polling commit statuses or fetching repo metadata for every job step. | Use webhook events instead of polling; batch check-run updates; authenticate as a Forge App with per-installation rate-limit scaling. |
| **Merge-queue split-brain** | External CI reports status on the PR `head_sha`, but the forge's merge queue tests `gh-readonly-queue/main/...` and waits indefinitely. | Subscribe to `merge_group` (GitHub) or merge-train pipeline events and report check runs against the merge-group `head_sha`. |
| **Silent webhook drops** | Ingress pod restarts or firewall drops traffic during a deploy. | Run a periodic reconciliation cron (every 5–10 minutes) querying open PRs whose latest commit lacks a check run, and backfill missed triggers. |

For details on how the runners executing these external jobs are provisioned, cached, and isolated, continue to [Pipelines and Runners](04-pipelines-and-runners.md).
