---
title: State Surgery, Import, Drift, and Terraform Conversion
---

# State Surgery, Import, Drift, and Terraform Conversion

Real-world infrastructure rarely starts from an empty greenfield account. Teammates click buttons in the cloud console during an incident, legacy buckets predate your IaC repo, refactoring a `ComponentResource` changes resource URNs, and teams migrate existing Terraform HCL codebases into Python. Treating state as an opaque black box leads to accidental replacements or orphaned cloud resources. Mastering `pulumi refresh`, `pulumi import`, `pulumi state` surgery, and `pulumi convert` keeps your state checkpoint accurate without risking live production workloads.

![Pulumi state reconciliation and surgery showing Desired Program, State Checkpoint with state commands, and Live Cloud APIs synchronized by refresh and import.](../../images/diagram-pulumi-state-drift.svg)

## Three sources of truth and how commands reconcile them

Every IaC incident comes down to a mismatch among three states: **your code** (desired state), **your checkpoint** (Pulumi state), and **live cloud APIs** (actual reality).

| Command | Direction of sync | Touches cloud resources? | When to use |
| :--- | :--- | :--- | :--- |
| `pulumi up` | Code -> State & Cloud | **Yes** (creates, updates, deletes) | Normal convergence of code changes to live infrastructure |
| `pulumi refresh` | Cloud -> State | Read-only (`Read` RPCs) | Reconcile out-of-band console edits or manual deletions into state |
| `pulumi import` | Cloud -> State + Code | Read-only (`Read` RPCs) | Adopt existing cloud resources into Pulumi management |
| `pulumi state <op>` | State only (URN/flags) | **No** | Rename logical names, unprotect, move across stacks, or untrack safely |
| `pulumi convert` | HCL / YAML -> Pulumi code | **No** | Translate existing Terraform `.tf` projects into Python/TS/Go |

> [!CAUTION]
> **Never hand-edit raw state JSON as your first resort**
>
> Editing `pulumi stack export` output manually bypasses dependency graph checks, provider references, and secret encryption wrappers. Always reach for `pulumi refresh` and `pulumi state` subcommands first, and take a checkpoint backup (`pulumi stack export --file backup.json`) before performing major state surgery.

## Detecting and reconciling drift with `pulumi refresh`

Drift occurs when live infrastructure changes outside Pulumi—for example, someone edits a security group rule in the AWS Console or deletes a staging bucket manually. Running `pulumi refresh` queries every resource's provider `Read` method and updates the state checkpoint to match reality:

```bash
# Preview what drifted without mutating state
pulumi refresh --preview-only --diff

# Apply the refreshed reality to state
pulumi refresh --yes

# Gate CI or scheduled drift checks: fail if ANY drift exists
pulumi refresh --preview-only --expect-no-changes
```

Notice what `pulumi refresh` does **not** do: it does **not** edit your `__main__.py`. After `refresh` updates state to match the console edit, the next `pulumi preview` shows the difference between your code and the refreshed reality so you can decide whether to revert the console change (`pulumi up`) or update your Python code to match it.

> [!TIP]
> **Use `--run-program` during refresh with dynamic providers or explicit `Provider` resources**
>
> Starting in recent Pulumi v3 releases, `pulumi refresh --run-program` executes your program's provider definitions before refreshing, preventing errors when provider credentials or endpoints are computed dynamically in code.

## Adopting existing infrastructure with `pulumi import`

You have two ways to bring pre-existing cloud resources under Pulumi control without recreating them:

### 1. CLI single-resource and bulk import

To import a single resource and let Pulumi print the matching Python declaration skeleton:

```bash
pulumi import aws:s3/bucket:Bucket legacy-logs my-existing-logs-bucket
```

For migrating dozens of resources at once, use a bulk import JSON descriptor:

```json
{
  "resources": [
    {
      "type": "aws:ec2/vpc:Vpc",
      "name": "shared-vpc",
      "id": "vpc-0a1b2c3d4e5f60001"
    },
    {
      "type": "aws:ec2/subnet:Subnet",
      "name": "private-a",
      "id": "subnet-0a1b2c3d4e5f60002",
      "parent": "urn:pulumi:prod::net::aws:ec2/vpc:Vpc::shared-vpc"
    }
  ]
}
```

```bash
pulumi import --file import.json --protect=true --out imported_resources.py
```

By default, `pulumi import` marks imported resources with `protect: true` so a typo in the generated code cannot accidentally delete an existing production resource on the next `pulumi up`. Once `pulumi preview` reports zero unexpected diffs, remove `protect=True` (or keep it on critical stateful resources).

### 2. Inline `ResourceOptions(import_=...)`

When you already wrote the resource class in Python, pass `import_` directly in `ResourceOptions`:

```python
import pulumi
import pulumi_aws as aws

bucket = aws.s3.Bucket(
    "legacy-logs",
    bucket="my-existing-logs-bucket",
    opts=pulumi.ResourceOptions(import_="my-existing-logs-bucket"),
)
```

After running `pulumi up` once to bind state, **remove `import_`** from `ResourceOptions` so future changes manage the resource normally.

## Surgical state operations (`pulumi state`)

When refactoring infrastructure code, `pulumi state` rewrites checkpoint metadata directly without touching live cloud resources.

### `pulumi state rename`: rename logical names without replacement

Changing `"old-db"` to `"orders-db"` in Python changes the URN, which plans a destructive delete-and-recreate (`+-`). Either add `pulumi.Alias(name="old-db")` in code ([Component Resources](../01-foundations/06-component-resources.md)) or rename the URN directly in state:

```bash
pulumi state rename \
  'urn:pulumi:dev::orders::random:index/randomPet:RandomPet::old-name' \
  orders-pet
```

### `pulumi state unprotect`: unlock protected resources

When `protect=True` blocks an intentional deletion or replacement:

```bash
# Unprotect one resource by URN
pulumi state unprotect 'urn:pulumi:dev::orders::aws:rds/instance:Instance::orders-db'

# Or unprotect everything in a disposable dev stack before destroy
pulumi state unprotect --all --yes
```

### `pulumi state delete`: untrack without destroying in the cloud

If you want Pulumi to stop managing a resource (for instance, transferring ownership to another team or stack) while leaving the live cloud object untouched:

```bash
pulumi state delete 'urn:pulumi:dev::orders::aws:s3/bucket:Bucket::shared-audit'
```

If another resource in state still references that URN in its `dependencies` array, Pulumi refuses to delete it until you remove the reference or pass `--target-dependents`.

### `pulumi state move`: split monolithic stacks safely

As stacks grow, teams frequently split a monolith into Foundation and Platform stacks ([Cloud Composition Patterns](../03-providers-and-platforms/02-cloud-patterns-aws-gcp-azure.md)). `pulumi state move` transfers resources and their dependency edges cleanly between stacks:

```bash
pulumi state move \
  --source org/monolith/prod \
  --dest org/networking/prod \
  'urn:pulumi:prod::monolith::aws:ec2/vpc:Vpc::core-vpc'
```

## Migrating from Terraform HCL with `pulumi convert`

If you have existing Terraform modules or HCL files, `pulumi convert` translates `.tf` declarations, variables, outputs, and provider references into idiomatic Python:

```bash
pulumi convert \
  --from terraform \
  --language python \
  --out ./pulumi-migrated
```

To migrate **both** code and existing state without recreating live infrastructure:
1. Convert the HCL directory with `pulumi convert --from terraform --language python`.
2. Export Terraform's resource IDs (or generate an `import.json` file from `terraform show -json`).
3. Import live resources into the new Pulumi stack (`pulumi import --file import.json`) and run `pulumi preview --diff` until zero creates, updates, or replacements remain.

## Hands-on lab: state surgery, local import, and Terraform conversion

In this lab you will perform real `pulumi state` operations on a local `pulumi_random` stack and convert a Terraform HCL snippet into Python using `pulumi convert` — completely offline and at zero cloud cost.

### Step 1: Create a stack with a protected resource

```bash
pulumi login --local
mkdir -p ~/pulumi-labs/10-state-surgery/app && cd ~/pulumi-labs/10-state-surgery/app
pulumi new python --name state-lab --description "State surgery lab" --stack dev --yes
./venv/bin/pip install pulumi-random
```

Replace `__main__.py`:

```python
import pulumi
import pulumi_random as random

pet = random.RandomPet(
    "legacy-pet",
    length=2,
    separator="-",
    opts=pulumi.ResourceOptions(protect=True),
)

pulumi.export("pet_name", pet.id)
```

Deploy and inspect the exact URN:

```bash
pulumi up --yes
pulumi stack --show-urns
```

### Step 2: Practice `unprotect`, `rename`, and `delete`

Copy the `RandomPet` URN printed by `pulumi stack --show-urns` (it ends with `::legacy-pet`):

```bash
URN=$(pulumi stack export | python3 -c "import json,sys; print([r['urn'] for r in json.load(sys.stdin)['deployment']['resources'] if 'RandomPet' in r['type']][0])")
echo "$URN"

# 1. Verify deletion is blocked while protect=True
pulumi destroy --yes || echo "Blocked by protect=True as expected"

# 2. Rename logical name in state AND update __main__.py to match
pulumi state rename "$URN" renamed-pet
```

Update `__main__.py` so the resource logical name is `"renamed-pet"` and `protect=False`:

```python
import pulumi
import pulumi_random as random

pet = random.RandomPet("renamed-pet", length=2, separator="-")
pulumi.export("pet_name", pet.id)
```

Unprotect the resource in state and verify zero replacements on preview:

```bash
NEW_URN=$(pulumi stack export | python3 -c "import json,sys; print([r['urn'] for r in json.load(sys.stdin)['deployment']['resources'] if 'RandomPet' in r['type']][0])")
pulumi state unprotect "$NEW_URN" --yes
pulumi preview --diff   # Should show 0 replaced, 0 created, 0 deleted (only protect metadata update if needed)
```

Now untrack the resource with `pulumi state delete` and observe that `pulumi stack --show-urns` shows zero `RandomPet` resources, then re-import it using `pulumi import`:

```bash
PET_ID=$(pulumi stack output pet_name)
pulumi state delete "$NEW_URN" --yes
pulumi import random:index/randomPet:RandomPet renamed-pet "$PET_ID" --protect=false --yes
pulumi preview   # Zero changes: existing ID is adopted back into state
```

### Step 3: Convert a Terraform HCL config to Python

```bash
mkdir -p ~/pulumi-labs/10-state-surgery/tf-src && cd ~/pulumi-labs/10-state-surgery/tf-src
cat << 'EOF' > main.tf
terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

resource "random_pet" "service" {
  length    = 2
  separator = "-"
}

output "service_id" {
  value = random_pet.service.id
}
EOF

pulumi convert --from terraform --language python --out ../py-converted --generate-only
cat ../py-converted/__main__.py
```

Inspect `../py-converted/__main__.py` and `../py-converted/Pulumi.yaml` to see how Pulumi maps Terraform `resource` and `output` blocks into Python classes and `pulumi.export(...)`.

### Step 4: Clean up

```bash
cd ~/pulumi-labs/10-state-surgery/app
pulumi destroy --yes
pulumi stack rm dev --yes
```

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Running `pulumi state rename` without updating Python code | Next `pulumi up` deletes the renamed URN and creates the old name again | Always update `__main__.py` and state together, then verify with `pulumi preview` |
| Leaving `import_="<id>"` in `ResourceOptions` | Engine treats the resource as an import assertion on future updates | Remove `import_` immediately after the first successful `pulumi up` |
| Skipping `pulumi stack export` before bulk state surgery | No clean rollback point if a `delete` or `move` targets the wrong URN | Export a backup snapshot (`pulumi stack export --file pre-surgery.json`) first |
| Assuming `pulumi refresh` fixes your code | Drift returns on the next `pulumi up` because `__main__.py` is unchanged | Reconcile code and state together after reviewing `refresh --diff` |

## Summary

- Keep code, state, and cloud aligned using `pulumi refresh` (cloud -> state) and `pulumi up` (code -> cloud).
- Adopt pre-existing resources without downtime via `pulumi import` (single, bulk `--file`, or `ResourceOptions(import_=...)`).
- Use `pulumi state rename`, `unprotect`, `delete`, and `move` for surgical checkpoint edits, and `pulumi convert` to translate Terraform HCL into Python.

## Sources

- [Pulumi Refresh](https://www.pulumi.com/docs/iac/cli/commands/pulumi_refresh/)
- [Adopting Existing Resources (`pulumi import`)](https://www.pulumi.com/docs/iac/guides/adopting-existing-resources/)
- [State Surgery (`pulumi state`)](https://www.pulumi.com/docs/iac/cli/commands/pulumi_state/)
- [Converting Terraform HCL to Pulumi](https://www.pulumi.com/docs/iac/guides/migration/migrating-to-pulumi/migrating-from-terraform/)
