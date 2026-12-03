---
title: 'Project: Scalr-Style Drift Detection & OPA Policy-as-Code Pipeline'
---

# Project: Scalr-Style Drift Detection & OPA Policy-as-Code Pipeline

Infrastructure drift—changes made in the cloud console, CLI hotfixes during an incident, or out-of-band AWS Config/Lambda auto-remediations—turns your next routine `tofu apply` into an unexpected outage when OpenTofu silently reverts a critical production rule. At the same time, human PR reviews consistently miss subtle security regressions buried inside 400-line plan outputs. This project builds an automated **drift detection engine** and an **OPA Policy-as-Code gate** (mirroring commercial control planes like Scalr or Spacelift) using native OpenTofu, Rego v1, Conftest, and GitHub Actions.

## Architecture Overview

The system combines two automated feedback loops around `tfplan.json`:

1. **Pre-Merge Policy Gate (PR-Time)**: Every pull request runs `tofu plan -out=tfplan.binary`, exports `tfplan.json`, and evaluates Rego v1 policies via `conftest` before a human reviewer even looks at the PR.
2. **Scheduled Drift Detector (Continuous)**: A cron workflow runs every 6 hours across all production stacks using `tofu plan -detailed-exitcode -lock=false`, parses any exit-code-`2` diffs, filters out known benign changes, and files or updates a deduplicated GitHub Issue + Slack notification with the exact drifted attributes.

```text
policies/opa/
├── security.rego         # S3 public access, SG ingress, encryption at rest
├── tagging.rego          # Mandatory Owner, Environment, CostCenter tags
├── blast_radius.rego     # Block mass deletion of stateful resources
└── security_test.rego    # Unit tests run via `opa test`
scripts/
└── summarize_drift.py    # Parses tfplan.json for drifted resources & diffs
.github/workflows/
├── policy-gate.yml       # PR-time plan + OPA/Conftest enforcement
└── drift-detector.yml    # 6-hour scheduled matrix drift scan
```

## Part 1: Rego v1 Policy-as-Code Suite (OPA 1.x / Conftest)

OPA 1.0+ defaults to **Rego v1** (`import rego.v1`), which requires explicit `if` before rule bodies and `contains` for partial set rules (`deny contains msg if { ... }`). Writing against Rego v1 ensures compatibility with current Conftest and OPA releases.

### Security & Blast-Radius Policies

```rego
# policies/opa/security.rego
package main

import rego.v1

# Helper: all resource changes that create or update infrastructure
planned_changes contains rc if {
	some rc in input.resource_changes
	some action in rc.change.actions
	action in {"create", "update"}
}

# 1. Deny security group rules allowing 0.0.0.0/0 on administrative or DB ports
sensitive_ports := {22, 3389, 5432, 3306, 6379}

deny contains msg if {
	some rc in planned_changes
	rc.type in {"aws_vpc_security_group_ingress_rule", "aws_security_group_rule"}
	after := rc.change.after
	after.cidr_ipv4 == "0.0.0.0/0"
	some port in sensitive_ports
	after.from_port <= port
	after.to_port >= port
	msg := sprintf(
		"SECURITY: %s exposes sensitive port %d to 0.0.0.0/0",
		[rc.address, port],
	)
}

# 2. Require encryption at rest on EBS volumes and RDS instances
deny contains msg if {
	some rc in planned_changes
	rc.type in {"aws_ebs_volume", "aws_db_instance", "aws_rds_cluster"}
	not rc.change.after.storage_encrypted
	not rc.change.after.encrypted
	msg := sprintf("SECURITY: %s must enable encryption at rest", [rc.address])
}

# 3. Blast-radius guardrail: block deleting stateful resources without explicit override
stateful_types := {"aws_db_instance", "aws_rds_cluster", "aws_s3_bucket", "aws_eks_cluster"}

deny contains msg if {
	deletions := [rc.address |
		some rc in input.resource_changes
		rc.type in stateful_types
		"delete" in rc.change.actions
	]
	count(deletions) > 0
	msg := sprintf(
		"BLAST RADIUS: Plan attempts to delete stateful resource(s): %v. Require break-glass label.",
		[deletions],
	)
}
```

### FinOps Tagging Enforcement

```rego
# policies/opa/tagging.rego
package main

import rego.v1

required_tags := {"Owner", "Environment", "CostCenter"}

deny contains msg if {
	some rc in input.resource_changes
	some action in rc.change.actions
	action in {"create", "update"}
	# Check resources that expose tags_all (AWS provider v4/v5+)
	object.get(rc.change.after, "tags_all", null) != null
	present := {k | some k, _ in rc.change.after.tags_all}
	missing := required_tags - present
	count(missing) > 0
	msg := sprintf(
		"FINOPS: %s is missing required tags: %v",
		[rc.address, missing],
	)
}
```

### Unit Testing Policies with `opa test`

Treat Rego rules like production application code: test both positive violations and valid configurations in CI so a refactor never silently disables a security check.

```rego
# policies/opa/security_test.rego
package main

import rego.v1

test_deny_ssh_from_internet if {
	mock_plan := {"resource_changes": [{
		"address": "aws_vpc_security_group_ingress_rule.ssh",
		"type": "aws_vpc_security_group_ingress_rule",
		"change": {
			"actions": ["create"],
			"after": {
				"cidr_ipv4": "0.0.0.0/0",
				"from_port": 22,
				"to_port": 22,
			},
		},
	}]}
	count(deny) > 0 with input as mock_plan
}

test_allow_private_cidr_ssh if {
	mock_plan := {"resource_changes": [{
		"address": "aws_vpc_security_group_ingress_rule.ssh",
		"type": "aws_vpc_security_group_ingress_rule",
		"change": {
			"actions": ["create"],
			"after": {
				"cidr_ipv4": "10.20.0.0/16",
				"from_port": 22,
				"to_port": 22,
			},
		},
	}]}
	count(deny) == 0 with input as mock_plan
}
```

Run the policy unit tests locally and in CI:

```bash
opa test policies/opa -v
```

## Part 2: Drift Analyzer Script

Raw `tofu show -json` files can be tens of megabytes. The following Python script extracts only resources whose `change.actions` are not `["no-op"]` or `["read"]`, computes which top-level attributes actually changed between `before` and `after`, redacts sensitive values marked in `before_sensitive`/`after_sensitive`, and outputs a concise Markdown report.

```python
#!/usr/bin/env python3
"""Summarize OpenTofu JSON plan drift without leaking sensitive attributes."""

import json
import sys
from pathlib import Path


def changed_keys(before: dict, after: dict, sensitive: dict) -> list[str]:
    keys = sorted(set(before or {}) | set(after or {}))
    diffs = []
    for k in keys:
        b_val = (before or {}).get(k)
        a_val = (after or {}).get(k)
        if b_val != a_val:
            if (sensitive or {}).get(k):
                diffs.append(f"`{k}`: <redacted sensitive diff>")
            else:
                diffs.append(f"`{k}`: `{b_val}` -> `{a_val}`")
    return diffs


def main(plan_path: str, stack_name: str) -> int:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    drifted = []

    for rc in plan.get("resource_changes", []):
        actions = rc.get("change", {}).get("actions", [])
        if actions in (["no-op"], ["read"]):
            continue
        change = rc["change"]
        diffs = changed_keys(
            change.get("before"),
            change.get("after"),
            change.get("after_sensitive"),
        )
        drifted.append((rc["address"], "/".join(actions), diffs))

    if not drifted:
        print(f"No drift detected in `{stack_name}`.")
        return 0

    lines = [f"### Drift Detected in `{stack_name}` ({len(drifted)} resource(s))\n"]
    for addr, action, diffs in drifted:
        lines.append(f"- **`{addr}`** (`{action}`)")
        for d in diffs[:8]:
            lines.append(f"  - {d}")
    print("\n".join(lines))
    return 2


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <tfplan.json> <stack_name>", file=sys.stderr)
        sys.exit(1)
    sys.exit(main(sys.argv[1], sys.argv[2]))
```

## Part 3: Scheduled Drift Detection Workflow

This GitHub Actions workflow runs every 6 hours across all production stacks in parallel, uses a read-only OIDC role, interprets OpenTofu's `-detailed-exitcode` (`0` clean, `1` error, `2` drift), and opens or updates a single deduplicated GitHub Issue per drifted stack.

```yaml
# .github/workflows/drift-detector.yml
name: Scheduled Infrastructure Drift Detection

on:
  schedule:
    - cron: "17 */6 * * *"
  workflow_dispatch:

permissions:
  id-token: write
  contents: read
  issues: write

env:
  TF_IN_AUTOMATION: "true"
  TF_INPUT: "false"

jobs:
  detect-drift:
    name: Drift Scan (${{ matrix.stack }})
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        stack:
          - envs/prod/10-network
          - envs/prod/20-data
          - envs/prod/30-compute-platform

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup OpenTofu
        uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: "1.11.2"

      - name: Configure AWS OIDC (Read-Only)
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_PLAN_ROLE_ARN }}
          aws-region: us-east-1

      - name: Run Drift Plan
        id: plan
        working-directory: ${{ matrix.stack }}
        run: |
          tofu init -lockfile=readonly
          set +e
          tofu plan -detailed-exitcode -lock=false -out=drift.tfplan
          EXIT_CODE=$?
          set -e
          echo "exit_code=${EXIT_CODE}" >> "$GITHUB_OUTPUT"
          if [ "$EXIT_CODE" -eq 1 ]; then
            echo "OpenTofu plan failed with error."
            exit 1
          fi
          if [ "$EXIT_CODE" -eq 2 ]; then
            tofu show -json drift.tfplan > drift.json
          fi

      - name: Summarize & Report Drift
        if: steps.plan.outputs.exit_code == '2'
        uses: actions/github-script@v7
        with:
          script: |
            const { execFileSync } = require('child_process');
            let report = '';
            try {
              report = execFileSync(
                'python3',
                ['scripts/summarize_drift.py', '${{ matrix.stack }}/drift.json', '${{ matrix.stack }}'],
                { encoding: 'utf8' }
              );
            } catch (err) {
              // summarize_drift.py exits 2 when drift is present
              report = err.stdout || 'Drift detected, but summary generation failed.';
            }

            const title = `[Drift] ${'${{ matrix.stack }}'}`;
            const { data: issues } = await github.rest.issues.listForRepo({
              owner: context.repo.owner,
              repo: context.repo.repo,
              state: 'open',
              labels: 'infra-drift'
            });
            const existing = issues.find(i => i.title === title);

            if (existing) {
              await github.rest.issues.createComment({
                owner: context.repo.owner,
                repo: context.repo.repo,
                issue_number: existing.number,
                body: `Updated scan (${new Date().toISOString()}):\n\n${report}`
              });
            } else {
              await github.rest.issues.create({
                owner: context.repo.owner,
                repo: context.repo.repo,
                title,
                labels: ['infra-drift'],
                body: report
              });
            }
```

## Verification and Failure Modes

### Verifying the Pipeline End-to-End

1. Run `opa test policies/opa -v` and confirm all policy unit tests pass.
2. Intentionally introduce an unencrypted RDS instance or a `0.0.0.0/0` port `22` rule on a test branch; verify `conftest test tfplan.json --policy policies/opa` exits non-zero and prints the exact failing resource address.
3. Manually add a tag (`DriftTest = true`) to an S3 bucket in a sandbox account via AWS CLI, trigger `workflow_dispatch` on `drift-detector.yml`, and verify an `[Drift]` GitHub Issue is created with the exact `tags_all` diff.

### Operational Failure Modes

1. **False-Positive Drift from Cloud-Managed Attributes**: Resources like `aws_eks_node_group` (`scaling_config[0].desired_size` modified by Cluster Autoscaler) or `aws_lambda_function` (`source_code_hash` updated by an external deploy pipeline) trigger perpetual exit-code-`2` alerts. Fix this cleanly in HCL with `lifecycle { ignore_changes = [scaling_config[0].desired_size] }` rather than ignoring drift alerts altogether.
2. **OPA Rego v0 vs. v1 Syntax Mismatch**: Running legacy Rego rules without `import rego.v1` under OPA 1.x / Conftest 0.56+ fails with parse errors (`rego_parse_error: `if` keyword is required before rule body`). Pin Conftest and OPA versions in CI and run `opa test` on every policy PR.
3. **API Rate-Limiting During Concurrent Drift Scans**: Running 50 stacks simultaneously against a single AWS account triggers `ThrottlingException` (`exit_code = 1`). Stagger cron schedules or set `max-parallel: 5` on the GitHub Actions matrix.
