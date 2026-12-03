---
title: State Surgery, Import, Drift, and Terraform Conversion
---

# State Surgery, Import, Drift, and Terraform Conversion

![Three-way reconciliation between Desired Code, State Checkpoint, and Live Cloud APIs using refresh, import, state surgery, and pulumi convert.](../../images/diagram-pulumi-state-drift.svg)

In steady state, your Python code, your Pulumi state checkpoint, and the live cloud APIs agree. In real operations, they diverge: someone edits a security group in the AWS console, a team refactors a `ComponentResource` hierarchy and accidentally changes resource URNs, or an organization migrates legacy Terraform HCL into Python.

Resolving these mismatches safely requires understanding three-way reconciliation and using Pulumi's state tools (`refresh`, `import`, `state`, `stack export`/`import`, and `convert`) without destroying live infrastructure.

## Three-Way Reconciliation and Drift Detection

Every `pulumi up` compares three sources of truth:

1. **Desired Code**: What your Python program declares right now.
2. **State Checkpoint**: The last recorded inputs, outputs, and cloud IDs in the backend.
3. **Live Cloud APIs**: The actual attributes returned by AWS, GCP, Azure, or Kubernetes.

By default, `pulumi preview` and `pulumi up` compare **Desired Code** against **State Checkpoint** for speed, trusting that the checkpoint reflects reality. When out-of-band console edits occur, the checkpoint goes stale.

### `pulumi refresh` and `--expect-no-changes`

`pulumi refresh` queries Live Cloud APIs for every resource in the checkpoint and updates the checkpoint to match reality—without touching your Python code or modifying cloud resources.

```bash
# Reconcile state with live cloud resources (interactive confirmation)
pulumi refresh --stack prod

# Automated drift check in CI: fail if live cloud differs from state
pulumi refresh --stack prod --expect-no-changes --non-interactive
```

When `--expect-no-changes` is passed and drift exists, `pulumi refresh` exits with a non-zero code without mutating the checkpoint, making it ideal for scheduled drift-detection jobs.

> [!NOTE]
> `pulumi refresh` updates *state*, not *code*. After refreshing, run `pulumi preview` to see whether your Python code now differs from the refreshed state and needs an update or a code fix.

## Importing Existing Resources

When infrastructure was created manually or by another tool, `pulumi import` adopts it into your state checkpoint and generates matching Python code.

### Single-Resource Import

Pass the Pulumi resource type, logical name, and cloud provider ID:

```bash
pulumi import aws:s3/bucketV2:BucketV2 legacy_assets my-existing-bucket-2026
```

Pulumi reads the live bucket from AWS, writes it into the stack checkpoint, and prints the Python resource definition to stdout so you can paste it into `__main__.py`.

### Bulk JSON Import

For dozens of resources, list them in an `import.json` file and run a single bulk import:

```json
{
  "resources": [
    {
      "type": "aws:ec2/vpc:Vpc",
      "name": "core-vpc",
      "id": "vpc-0a1b2c3d4e5f"
    },
    {
      "type": "aws:ec2/subnet:Subnet",
      "name": "public-a",
      "id": "subnet-0123456789ab",
      "parent": "urn:pulumi:prod::network::aws:ec2/vpc:Vpc::core-vpc"
    }
  ]
}
```

```bash
pulumi import --file import.json --out imported_resources.py
```

The `--out` flag writes the generated Python classes directly to `imported_resources.py`, ready to be integrated and cleaned up.

## `pulumi state` Surgery Commands

Refactoring Python code—renaming a resource, wrapping resources inside a new `ComponentResource`, or moving a resource between stacks—changes its **URN**. Because Pulumi keys resources in state by URN, a URN change looks like a *delete old + create new* unless you update state or set `aliases`.

| Command | Purpose | When to use |
| :--- | :--- | :--- |
| `pulumi state rename` | Change a resource's logical name or parent in state | You renamed a resource in Python without adding `aliases` |
| `pulumi state move` | Transfer resources from one stack to another | Splitting a monolith stack into smaller stacks |
| `pulumi state unprotect` | Clear the `protect: true` flag on a resource | You intentionally need to delete or replace a protected DB |
| `pulumi state delete` | Remove a resource from state *without* deleting it in the cloud | Abandoning a resource or fixing a broken deletion |
| `pulumi state taint` | Mark a resource for forced replacement on the next `up` | A VM or instance is corrupted and needs recreation |

### Examples

```bash
# Rename a resource URN in state to match refactored Python code
pulumi state rename \
  'urn:pulumi:prod::app::aws:s3/bucketV2:BucketV2::old-name' \
  new-name

# Move a VPC and its dependencies from monolith-prod to network-prod
pulumi state move --source monolith-prod --dest network-prod \
  'urn:pulumi:monolith-prod::infra::aws:ec2/vpc:Vpc::core'

# Unprotect a database before intentional removal
pulumi state unprotect 'urn:pulumi:prod::app::aws:rds/instance:Instance::primary'

# Force recreation of a specific resource on next pulumi up
pulumi state taint 'urn:pulumi:prod::app::aws:ec2/instance:Instance::bastion'
```

> [!CAUTION]
> `pulumi state delete` removes Pulumi's tracking record for a resource *without* calling the cloud provider's delete API. The cloud resource continues running and billing until deleted manually or re-imported.

## Checkpoint Backup and Restore

Before performing any non-trivial state surgery, export a snapshot of the stack checkpoint. A checkpoint is a versioned JSON document containing every resource URN, input, output, dependency edge, and pending operation.

```bash
# 1. Back up the current state checkpoint
pulumi stack export --stack prod --file prod-backup-2026-12-03.json

# 2. Perform state surgery or manual JSON repair (e.g. removing stuck pending_operations)
# ...

# 3. Restore from backup if anything goes wrong
pulumi stack import --stack prod --file prod-backup-2026-12-03.json
```

> [!WARNING]
> Exported checkpoints contain decrypted or ciphertext secrets depending on your secrets provider and flags. Treat `prod-backup-*.json` as sensitive credentials and delete local copies once verification succeeds.

## Converting Terraform HCL to Python

Teams migrating from Terraform can translate `.tf` files—and optionally `.tfstate`—into idiomatic Python with `pulumi convert`.

```bash
# Convert a Terraform directory into a Python Pulumi project
pulumi convert \
  --from terraform \
  --language python \
  --out ./migrated-pulumi-app
```

`pulumi convert` parses HCL blocks, variables, `locals`, `for_each` loops, and data sources, emitting `Pulumi.yaml`, `requirements.txt`, and `__main__.py`.

To migrate live infrastructure without recreating it:
1. Run `pulumi convert --from terraform --language python --out ./migrated`.
2. Import existing cloud resources using `pulumi import --file` (or map them via `pulumi state` if using a state migration tool).
3. Run `pulumi preview` until the diff reports **0 changes**.

## Runnable Local State-Surgery Lab

This lab uses `pulumi_random` and a local `file://` backend so you can practice `export`, `rename`, `taint`, `unprotect`, and `delete` safely with zero cloud accounts.

### 1. Create the Project

```bash
mkdir -p /tmp/state-lab/backend && cd /tmp/state-lab
export PULUMI_BACKEND_URL="file:///tmp/state-lab/backend"
export PULUMI_CONFIG_PASSPHRASE="lab"

cat <<'EOF' > Pulumi.yaml
name: state-lab
runtime: python
EOF

cat <<'EOF' > __main__.py
import pulumi
import pulumi_random as random

token = random.RandomId(
    "session-seed",
    byte_length=8,
    opts=pulumi.ResourceOptions(protect=True),
)
pulumi.export("seed_hex", token.hex)
EOF
```

### 2. Provision, Back Up, and Practice Surgery

```bash
python -m venv .venv && source .venv/bin/activate
pip install pulumi pulumi-random

pulumi stack init dev
pulumi up --yes

# Back up the checkpoint before surgery
pulumi stack export --file backup.json
```

Now rename `"session-seed"` to `"api-seed"` in `__main__.py` and run `pulumi preview`. Notice Pulumi plans to **create** `api-seed` and **fail** deleting `session-seed` because `protect=True` is set. Fix it with state surgery:

```bash
# Rename the URN in state to match the new code name
URN=$(pulumi stack --show-urns | grep session-seed | awk '{print $1}')
pulumi state rename "$URN" api-seed --yes

# Preview now shows 0 changes!
pulumi preview
```

Next, practice `taint` and `unprotect`:

```bash
NEW_URN=$(pulumi stack --show-urns | grep api-seed | awk '{print $1}')

# Force replacement of the random ID on the next up
pulumi state taint "$NEW_URN"
pulumi preview   # Shows +- replace

# Clear protection so destroy can succeed
pulumi state unprotect "$NEW_URN" --yes
pulumi destroy --yes
```

## Related Chapters

- [Projects and Stacks](../01-foundations/02-projects-and-stacks.md)
- [Inputs and Outputs](../01-foundations/04-inputs-and-outputs.md)
- [CI/CD Pipelines, OIDC, and Pulumi Deployments](05-cicd-and-pulumi-deployments.md)
