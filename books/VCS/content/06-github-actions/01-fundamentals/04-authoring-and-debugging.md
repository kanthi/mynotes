---
title: Authoring and Debugging
---

# Authoring and Debugging

Pushing trial-and-error commits to test workflow syntax wastes runner minutes and pollutes Git history. A fast authoring loop combines local static analysis (`actionlint`, `zizmor`), targeted container execution (`act`), structured GitHub CLI log inspection (`gh run`), and step-level debug diagnostics.

## Static Validation Before Pushing

Run static linters locally and in pre-commit/CI before any workflow change reaches `main`:

```bash
# Lint workflow YAML syntax, expressions, types, and embedded shell scripts (via shellcheck)
actionlint

# Audit workflows for security anti-patterns (script injection, unpinned actions, excessive permissions)
zizmor .github/workflows/
```

`actionlint` catches errors that GitHub only rejects at runtime:
- Referencing nonexistent `needs.<job>.outputs.<key>` or `steps.<id>.outputs.<key>` properties.
- Invalid cron schedules or unsupported `runs-on` labels.
- Unquoted variables, `SC2086` word-splitting, and bash syntax errors inside `run:` blocks.
- Missing `shell:` in composite actions.

## Local Execution with `act`

`nektos/act` executes `.github/workflows/*.yml` locally using Docker containers, allowing rapid iteration on build scripts and action inputs without waiting for remote runner queues.

```bash
# Dry-run the workflow graph to inspect job ordering and matrix expansion
act -n

# Run the 'test' job on pull_request with a custom event payload and local secrets file
act pull_request -j test \
  -e .github/testdata/pr-event.json \
  --secret-file .secrets \
  -P ubuntu-24.04=catthehacker/ubuntu:act-24.04
```

> [!WARNING]
> `act` is an approximation, not a 1:1 replica of GitHub-hosted runners. `GITHUB_TOKEN` lacks real GitHub API write scopes, OIDC token minting (`id-token: write`) is unavailable, `actions/cache` uses a local directory instead of the GitHub cache service, and `macos-*` / `windows-*` runners cannot be emulated inside Linux Docker containers.

## Live Diagnostics with `gh` CLI and Debug Logging

When a workflow fails on a remote runner, inspect logs directly from the terminal with the GitHub CLI (`gh`):

```bash
# List recent runs for the current branch
gh run list --branch "$(git branch --show-current)" --limit 10

# Stream live progress of an active run
gh run watch

# Print only the logs from failed steps of a specific run ID
gh run view 1234567890 --log-failed

# Re-run failed jobs with runner and step debug logging enabled
gh run rerun 1234567890 --failed --debug
```

To enable debug logging persistently on a repository or branch during troubleshooting, set the repository variables (or secrets):
- `ACTIONS_STEP_DEBUG=true`: Prints detailed step inputs, context evaluations, and action SDK `core.debug()` messages.
- `ACTIONS_RUNNER_DEBUG=true`: Prints runner host diagnostics, container startup logs, and artifact upload HTTP traces.

> [!NOTE]
> Remove `ACTIONS_STEP_DEBUG` and `ACTIONS_RUNNER_DEBUG` once investigation finishes. Verbose runner logs significantly inflate log size and slow down log rendering in the UI.

## Structured Log Grouping, Annotations, and Summaries

Improve failure triage by emitting collapsible log groups, inline PR diff annotations, and Markdown summaries from your scripts:

```bash
# Collapsible log section in the Actions UI
echo "::group::Dependency Tree"
go list -m all
echo "::endgroup::"

# Inline error annotation attached to a file and line in the PR diff
echo "::error file=cmd/server/main.go,line=42::Missing TLS configuration"

# Rich Markdown summary table on the workflow run overview
cat <<'EOF' >> "$GITHUB_STEP_SUMMARY"
## Test Coverage Summary
| Package | Coverage | Status |
| :--- | :--- | :--- |
| `internal/auth` | 94.2% | Pass |
| `internal/store` | 88.7% | Pass |
EOF
```

### Ephemeral Interactive Runner Access

For environment-specific failures that cannot be reproduced locally (such as runner kernel differences or network proxy behavior), temporarily attach an SSH session step gated on `workflow_dispatch` and a strict timeout:

```yaml
- name: Start tmate debug session
  if: ${{ failure() && github.event_name == 'workflow_dispatch' }}
  uses: mxschmitt/action-tmate@a527788688c2fb17d478580e965fc5065d280702 # v3.21.0
  timeout-minutes: 15
```

Never leave interactive shell steps enabled on `pull_request` or `push` workflows; anyone able to trigger a failure could otherwise inspect runner memory and environment variables.

## Common Debugging Failure Modes

- **Piped commands masking exit codes**: Although GitHub Actions enables `set -e -o pipefail` for `bash`, overriding `shell: sh` disables `pipefail`, causing `my-linter | tee report.txt` to exit `0` even when `my-linter` fails.
- **Unmasked secrets in debug output**: GitHub masks exact values of registered `secrets.*`, but base64-encoding or splitting a secret in a debug command bypasses masking and prints plaintext to logs.
- **Stale YAML on `pull_request_target`**: Debugging a `pull_request_target` workflow on a PR branch still executes the YAML from the **base branch** (`main`), not the PR branch—leading to confusion when edits appear to have no effect.
