---
title: Audit Trails
---

# Audit Trails

In regulated environments and high-assurance engineering teams, Git history serves as the system of record for who changed production code, who reviewed it, and which artifact was built from which commit. Relying solely on `git log` author fields is insufficient for an audit trail: `author` and `committer` strings are unverified free text, squashed merges erase intermediate review attribution, and force-pushes rewrite history unless prevented.

## Anatomy of Trustworthy Provenance

A defensible Git audit trail links four verifiable facts together:

```text
  Cryptographic Commit Signature (SSH / GPG / Sigstore)
        +
  Structured Commit Trailers (Co-authored-by, Reviewed-by, Signed-off-by)
        +
  Immutable Mainline (Protected branches, no force-push, signed merge/tag)
        +
  Build Attestation (SLSA provenance binding artifact digest -> exact commit SHA)
```

### Distinguishing Author, Committer, and Signer

Every Git commit records two identities:

- **`Author`** (`GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_AUTHOR_DATE`): Who originally wrote the patch.
- **`Committer`** (`GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`, `GIT_COMMITTER_DATE`): Who created this specific commit object (e.g., the maintainer who rebased or cherry-picked it).

Inspect both alongside signature verification in audit queries:

```bash
git log --format='%H | author:%an <%ae> (%ai) | committer:%cn <%ce> (%ci) | sig:%G? %GS' -n 10
```

The `%G?` format specifier outputs a machine-readable trust status:
- `G`: Good (valid) signature
- `B`: Bad signature
- `U`: Good signature with unknown validity (key not in `allowedSignersFile` or untrusted in GPG)
- `N`: No signature

## Structured Audit Metadata with Git Trailers

Git trailers (`git interpret-trailers`) embed machine-parseable `Key: Value` pairs at the bottom of commit messages. Unlike free-form prose, trailers survive `git log` formatting and can be enforced by `commit-msg` hooks or CI checks:

```text
payments: enforce idempotency key on refund endpoint

Prevents duplicate refunds when webhook retries overlap with manual
dashboard triggers.

Reviewed-by: Priya Nair <priya@example.com>
Ticket: PAY-4812
Signed-off-by: Alice Chen <alice@example.com>
```

Query and validate trailers programmatically using `git log`:

```bash
# Extract commit SHA, Ticket trailer, and signature status as tab-separated records
git log --format='%H%x09%(trailers:key=Ticket,valueonly,separator=,)%x09%G?' -n 20
```

Add trailers automatically during commit or cherry-pick workflows:

```bash
# Append a Reviewed-by trailer cleanly using git interpret-trailers
git commit --trailer "Reviewed-by: Priya Nair <priya@example.com>"
```

## Preserving Auditability Across Merges and Tags

### Avoiding Audit Blind Spots in Merge Strategies

- **Squash-and-merge** collapses 15 reviewed commits into one commit authored by the PR opener and committed by the forge bot, losing per-commit signatures unless the forge records `Co-authored-by` trailers and links to the PR review log.
- **Rebase-and-merge** rewrites commit hashes, invalidating original developer signatures.
- **Signed Merge Commits (`git merge --no-ff -S`)** preserve every original signed commit on the feature branch *and* add a signed merge commit by the integrator, keeping the entire provenance chain intact.

### Immutable Reflogs and Server-Side Push Logs

Local reflogs expire after 90 days by default (`gc.reflogExpire`), and bare server repositories often have `core.logAllRefUpdates = false`. For production Git servers, enable reflog recording or an append-only `post-receive` audit hook that ships `(old-sha, new-sha, refname, pusher-identity, timestamp)` to an immutable external log (such as syslog, S3 Object Lock, or SIEM):

```bash
#!/usr/bin/env bash
# Example server-side post-receive audit logger
set -euo pipefail

PUSHER="${GL_USERNAME:-${USER:-unknown}}"
TIMESTAMP="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

while read -r oldrev newrev refname; do
  logger -t git-audit "repo=${PWD} pusher=${PUSHER} ref=${refname} old=${oldrev} new=${newrev} ts=${TIMESTAMP}"
done
```

> [!IMPORTANT]
> Local `git log` cannot detect a force-push that happened *before* your last clone. Server-side `post-receive` logs and forge audit logs are the only authoritative record of ref rewrites (`oldrev -> newrev` non-fast-forward transitions).

## Binding Build Artifacts to Commits (SLSA Provenance)

An audit trail is incomplete if it stops at the repository: production incident response requires proving that container image `sha256:9f8e...` running in production was built from signed commit `a1b2c3d` and not a modified local checkout.

In 2025–2026 CI pipelines, pair signed release tags with **SLSA provenance attestations** (for example, `actions/attest-build-provenance` or `cosign attest`):

```bash
# Verify that a container image's provenance attestation points to the expected repo and tag
gh attestation verify oci://ghcr.io/org/payments:v2.4.0 \
  --owner org \
  --source-ref refs/tags/v2.4.0
```

## Exporting an Auditable Compliance Bundle

When an external auditor requests point-in-time proof of what shipped in a release range `v2.3.0..v2.4.0`:

```bash
# 1. Verify the release tag signature
git verify-tag v2.4.0

# 2. Export commits with signature status, author/committer timestamps, and trailers
git log v2.3.0..v2.4.0 \
  --format='{"commit":"%H","tree":"%T","author":"%an <%ae>","author_date":"%aI","committer":"%cn <%ce>","sig_status":"%G?","sig_key":"%GF","subject":"%s"}' \
  > release-v2.4.0-audit.jsonl

# 3. Fail the audit export if any commit in the range lacks a valid signature
if grep -q '"sig_status":"[BUNX]"' release-v2.4.0-audit.jsonl; then
  echo "ERROR: Unsigned or untrusted commit detected in release range" >&2
  exit 1
fi
```
