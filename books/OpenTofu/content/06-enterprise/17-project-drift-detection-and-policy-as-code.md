---
title: 'Project: Scalr-Style Drift Detection & OPA Policy-as-Code Pipeline'
---

# Project: Scalr-Style Drift Detection & OPA Policy-as-Code Pipeline

Build a self-hosted **Scalr/Spacelift-style governance pipeline** using **OpenTofu 1.13.2**, **Open Policy Agent (OPA) / Conftest**, and **GitHub Actions**. Every pull request runs `tofu fmt`, `tofu validate`, `trivy config`, and evaluates `tofu show -json tfplan` against versioned Rego rules before posting a human-readable plan diff on the PR. In parallel, a scheduled cron workflow detects out-of-band console drift across every production root and automatically opens or updates a remediation GitHub Issue and Slack alert.

## Repository Layout and Policy Boundaries

Keep policy definitions isolated from application roots and pinned by CI ([Testing, Validation, Formatting, and Policy Enforcement](../05-confidence/11-testing-validation-policy.md)):

```text
infra-governance/
├── .github/
│   └── workflows/
│       ├── pr-plan-and-policy.yml
│       └── scheduled-drift.yml
├── policy/
│   ├── iam_and_s3.rego
│   ├── blast_radius.rego
│   └── iam_and_s3_test.rego
└── roots/
    ├── network-prod/
    └── billing-prod/
```

## Step 1: Authoring Rego Guardrails Against Plan JSON

Conftest evaluates the JSON produced by `tofu show -json tfplan.binary`. Write rules against `input.resource_changes` so you catch computed violations—not only static HCL literals.

### IAM Wildcards, Public S3, and Unencrypted EBS (`policy/iam_and_s3.rego`)

```rego
package main

import rego.v1

deny contains msg if {
	rc := input.resource_changes[_]
	rc.type == "aws_iam_policy"
	"create" in rc.change.actions
	doc := json.unmarshal(rc.change.after.policy)
	stmt := doc.Statement[_]
	stmt.Effect == "Allow"
	actions := ensure_array(stmt.Action)
	"*" in actions
	msg := sprintf("IAM policy %s must not grant wildcard Action '*'", [rc.address])
}

deny contains msg if {
	rc := input.resource_changes[_]
	rc.type == "aws_s3_bucket_public_access_block"
	not is_delete_only(rc.change.actions)
	rc.change.after.block_public_acls != true
	msg := sprintf("S3 public access block %s must set block_public_acls = true", [rc.address])
}

deny contains msg if {
	rc := input.resource_changes[_]
	rc.type == "aws_ebs_volume"
	not is_delete_only(rc.change.actions)
	rc.change.after.encrypted != true
	msg := sprintf("EBS volume %s must enable encryption (encrypted = true)", [rc.address])
}

ensure_array(x) := x if is_array(x)
ensure_array(x) := [x] if not is_array(x)

is_delete_only(actions) if actions == ["delete"]
```

### Blast-Radius Gate (`policy/blast_radius.rego`)

Require explicit review approval (via an environment variable or PR label) whenever a plan deletes or replaces more than 5 resources:

```rego
package main

import rego.v1

deletes := [rc.address |
	rc := input.resource_changes[_]
	"delete" in rc.change.actions
]

deny contains msg if {
	count(deletes) > 5
	msg := sprintf("Blast-radius limit exceeded: %d resources scheduled for delete/replace (%v)", [count(deletes), deletes])
}
```

### Unit Testing Policies With `opa test` (`policy/iam_and_s3_test.rego`)

Always test your Rego rules as code so policy refactors cannot silently disable a guardrail:

```rego
package main

import rego.v1

test_denies_wildcard_iam if {
	result := deny with input as {"resource_changes": [{
		"address": "aws_iam_policy.bad",
		"type": "aws_iam_policy",
		"change": {
			"actions": ["create"],
			"after": {"policy": "{\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"*\",\"Resource\":\"*\"}]}"},
		},
	}]}
	count(result) == 1
}
```

Run `opa test policy/ -v` locally before committing policy changes.

## Step 2: Pull Request Plan, Policy Gate, and PR Comment Workflow

Wire `.github/workflows/pr-plan-and-policy.yml` so every PR affecting `roots/` runs formatting, Conftest policy checks, Trivy scanning, and posts the redacted plan diff onto the pull request:

```yaml
name: PR Plan and OPA Gate
on:
  pull_request:
    paths: ["roots/**", "modules/**", "policy/**"]

permissions:
  id-token: write
  contents: read
  pull-requests: write

jobs:
  plan-and-policy:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        root: [roots/network-prod, roots/billing-prod]
    steps:
      - uses: actions/checkout@v4
      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.13.2
      - name: Install Conftest and OPA
        run: |
          curl -sSL https://github.com/open-policy-agent/conftest/releases/download/v0.56.0/conftest_0.56.0_Linux_x86_64.tar.gz | tar xz -C /usr/local/bin conftest
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/tofu-readonly-plan
          aws-region: eu-west-1
      - name: Format, Init, Validate, and Plan
        id: tofu
        working-directory: ${{ matrix.root }}
        run: |
          tofu fmt -check -recursive
          tofu init -lockfile=readonly
          tofu validate
          tofu plan -out=tfplan.binary -no-color > plan.txt
          tofu show -json tfplan.binary > tfplan.json
      - name: Evaluate OPA Policy
        working-directory: ${{ matrix.root }}
        run: conftest test tfplan.json --policy ../../policy/
      - name: Post Plan Diff to PR
        if: always()
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const plan = fs.readFileSync('${{ matrix.root }}/plan.txt', 'utf8').slice(0, 60000);
            await github.rest.issues.createComment({
              issue_number: context.issue.number,
              owner: context.repo.owner,
              repo: context.repo.repo,
              body: `### OpenTofu Plan: \`${{ matrix.root }}\`\n<details><summary>Show Plan</summary>\n\n\`\`\`hcl\n${plan}\n\`\`\`\n</details>`
            });
```

## Step 3: Scheduled Drift Detection and Remediation Loop

Run a read-only `tofu plan -detailed-exitcode` every 6 hours using a dedicated read-only IAM role. Exit code `0` means zero drift; exit code `1` is a real error (missing credentials or broken provider); exit code `2` signals out-of-band drift:

```yaml
# .github/workflows/scheduled-drift.yml
name: Scheduled Drift Detection
on:
  schedule:
    - cron: "0 */6 * * *"
  workflow_dispatch:

permissions:
  id-token: write
  contents: read
  issues: write

jobs:
  drift-check:
    runs-on: ubuntu-latest
    strategy:
      fail-fast: false
      matrix:
        root: [roots/network-prod, roots/billing-prod]
    steps:
      - uses: actions/checkout@v4
      - uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: 1.13.2
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/tofu-readonly-plan
          aws-region: eu-west-1
      - name: Detect Out-of-Band Drift
        id: drift
        working-directory: ${{ matrix.root }}
        run: |
          tofu init -lockfile=readonly
          set +e
          tofu plan -detailed-exitcode -lock=false -no-color > drift.txt 2>&1
          code=$?
          set -e
          echo "exit_code=$code" >> "$GITHUB_OUTPUT"
          if [ "$code" -eq 1 ]; then
            cat drift.txt
            exit 1
          fi
      - name: Open Remediation Issue on Drift
        if: steps.drift.outputs.exit_code == '2'
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const diff = fs.readFileSync('${{ matrix.root }}/drift.txt', 'utf8').slice(0, 60000);
            await github.rest.issues.create({
              owner: context.repo.owner,
              repo: context.repo.repo,
              title: `[DRIFT] Out-of-band change detected in ${{ matrix.root }}`,
              labels: ['drift', 'ops'],
              body: `Scheduled \`tofu plan -detailed-exitcode\` exited with \`2\`.\n\n\`\`\`hcl\n${diff}\n\`\`\``
            });
```

> [!TIP]
> Pass `-lock=false` on read-only drift detection jobs so a scheduled cron check never acquires—or collides with—state locks held by an active deployment pipeline.

## Acceptance Drills and Verification

1. **Policy unit test gate:** Run `opa test policy/ -v` and confirm 100% of positive and negative Rego cases pass.
2. **Unsafe PR block drill:** Open a PR adding an `aws_iam_policy` with `"Action": "*"` or `aws_ebs_volume` with `encrypted = false`. Confirm `conftest test tfplan.json --policy ../../policy/` fails the PR check with a descriptive resource address before `tofu apply` can run.
3. **Out-of-band drift detection drill:** Manually add a tag or modify a security group description in the AWS console (or modify a local file tracked by `local_file` in a sandbox test), trigger `scheduled-drift.yml`, and verify `tofu plan -detailed-exitcode` exits with `2` and creates the `[DRIFT]` GitHub Issue containing the structured diff.
